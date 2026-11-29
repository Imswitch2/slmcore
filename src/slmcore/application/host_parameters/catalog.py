"""Discover parameter metadata and policy groups from the SLMCore schema.

Policy keys are scoped to each registered item, not to a physical SLM or
section. Similarly named groups on different targets cannot alias. Discovery
neither modifies runtime state nor grants host permissions.
"""
from __future__ import annotations

from dataclasses import dataclass,field,replace
from types import MappingProxyType
from typing import Any,Mapping

from ...core.engine.parameters import ParamSpec
from ...core.engine.registry import SLMRegistries
from ...core.engine.section.model import SLMSectionState
from ...core.engine.state import ParamPath


def _escape(segment: str) -> str:
    """Stable, unambiguous JSON-pointer-style path segment."""
    return segment.replace("~","~0").replace("/","~1")


def policy_key_for_path(path: ParamPath,spec: ParamSpec) -> str:
    if not path:
        raise ValueError("Policy keys require a parameter path")
    if spec.host_group:
        return "group:" + "/".join(map(_escape,path[:-1])) + ":" + _escape(spec.host_group)
    return "param:" + "/".join(map(_escape,path))


def restoration_key_for_path(path: ParamPath,spec: ParamSpec) -> str:
    """Identify an atomic override, independently of permission grouping.

    Most parameters restore individually even when they share a permission
    group. A declared coupled group requires one atomic restoration transaction;
    the service rejects such writes until its additional state is supported.
    """
    if not path:
        raise ValueError("Restoration keys require a parameter path")
    if spec.host_restore_group:
        return ("coupled:" + "/".join(map(_escape,path[:-1]))
                + ":" + _escape(spec.host_restore_group))
    return "param:" + "/".join(map(_escape,path))


@dataclass(frozen=True)
class HostParameterEntry:
    path: ParamPath
    spec: ParamSpec
    policy_key: str
    restoration_key: str
    # A field can be discovered from the registry but absent from the current
    # section topology (or its target/pattern can be inactive).
    present: bool = False
    available: bool = False
    value: Any = None

    @property
    def label(self) -> str:
        return self.spec.label_for(self.path[-1])


@dataclass(frozen=True)
class HostParameterCatalog:
    entries: tuple[HostParameterEntry,...]
    _by_path: Mapping[ParamPath,HostParameterEntry] = field(
        init=False,repr=False,compare=False,
    )
    _policy_groups: Mapping[str,tuple[HostParameterEntry,...]] = field(
        init=False,repr=False,compare=False,
    )

    def __post_init__(self) -> None:
        entries = tuple(self.entries)
        by_path = {entry.path:entry for entry in entries}
        if len(entries) != len(by_path):
            raise ValueError("Host parameter catalog contains duplicate paths")
        grouped: dict[str,list[HostParameterEntry]] = {}
        for entry in entries:
            if not entry.spec.hidden and entry.spec.policy_visible:
                grouped.setdefault(entry.policy_key,[]).append(entry)
        object.__setattr__(self,"entries",entries)
        object.__setattr__(self,"_by_path",MappingProxyType(by_path))
        object.__setattr__(self,"_policy_groups",MappingProxyType({
            key:tuple(members) for key,members in grouped.items()
        }))

    def get(self,path: ParamPath) -> HostParameterEntry | None:
        """Index-based lookup; does not inspect any runtime or rebuild metadata."""
        return self._by_path.get(tuple(path))

    def policy_groups(self) -> Mapping[str,tuple[HostParameterEntry,...]]:
        return self._policy_groups

    def for_runtime(self,runtime: Any) -> "HostParameterCatalog":
        """Project definitions onto the *current* runtime (no cached values)."""
        present = {parameter.path:parameter.value for parameter in runtime.iter_parameters()}
        state = runtime.state
        return HostParameterCatalog(tuple(
            replace(entry,
                    present=entry.path in present,
                    available=(entry.path in present and _is_active(state,entry.path)),
                    value=present.get(entry.path))
            for entry in self.entries
        ))

    def for_runtime_path(
        self,runtime: Any,path: ParamPath,*,include_value: bool=True,
    ) -> HostParameterEntry | None:
        """Resolve one path, optionally without accessing its live value."""
        definition = self.get(path)
        if definition is None:
            return None
        try:
            owner,key,_spec = runtime.resolve_parameter(definition.path)
        except KeyError:
            return definition  # Registered parameter, not present in this section.
        return replace(definition,present=True,
                       available=_is_active(runtime.state,definition.path),
                       value=owner.get_param_value(key) if include_value else None)


def _is_active(section: SLMSectionState,path: ParamPath) -> bool:
    if not path:
        return False
    if path[0] == "cgh" and len(path) >= 4:
        return bool(section.cgh.enabled and section.cgh.active
                    and section.cgh.selected_target == path[1])
    if path[0] in ("patterns","aberrations") and len(path) >= 4:
        group = getattr(section,path[0])
        if not group.enabled or not group.active:
            return False
        item = group.items.get(path[1])
        if item is None:
            return False
        if path[0] == "patterns":
            return bool(item.params.get_param_value("active"))
    return True


def registry_signature(registries: SLMRegistries) -> tuple:
    """Detect supported registry changes, including plugin registration/replacement.

    Registration objects and their ParamSpec mappings are immutable. A shallow
    identity signature detects edits to the registries' mutable dictionaries,
    without rebuilding a default section on routine capability queries.
    """
    return tuple(
        (name,tuple((key,id(registration)) for key,registration in getattr(registries,name).items()))
        for name in ("patterns","aberrations","targets","algorithms")
    )


def build_host_parameter_catalog(
    registries: SLMRegistries,
    *,
    runtime: Any = None,
) -> HostParameterCatalog:
    """Discover *all* registered ParamSpecs for policies and save review.

    Developer eligibility (``host_exposable``) is checked separately when
    authorizing host access. Inactive and unselected items remain discoverable.
    """
    if not isinstance(registries,SLMRegistries):
        raise TypeError("registries must be SLMRegistries")
    if runtime is not None and runtime.registries is not registries:
        raise ValueError("Runtime and catalog must use the same registries")
    # Build immutable metadata once; session services retain this result.
    template = SLMSectionState.create(registries)
    definitions = HostParameterCatalog(tuple(
        HostParameterEntry(
            path=parameter.path,
            spec=parameter.spec,
            policy_key=policy_key_for_path(parameter.path,parameter.spec),
            restoration_key=restoration_key_for_path(parameter.path,parameter.spec),
        ) for parameter in template.iter_parameters()
    ))
    return definitions if runtime is None else definitions.for_runtime(runtime)
