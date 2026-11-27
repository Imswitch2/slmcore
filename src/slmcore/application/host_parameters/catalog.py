"""Typed host-eligible parameter discovery from the authoritative SLMCore schema.

A policy key is scoped to the item (and later to the SLM/section by the
preferences query), so similarly named groups on two targets do not alias.
This module intentionally never modifies a runtime or grants permissions.
"""
from __future__ import annotations

from dataclasses import dataclass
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
    if not path or not spec.host_exposable:
        raise ValueError("Policy keys require an eligible parameter path")
    if spec.host_group:
        return "group:" + "/".join(map(_escape,path[:-1])) + ":" + _escape(spec.host_group)
    return "param:" + "/".join(map(_escape,path))


@dataclass(frozen=True)
class HostParameterEntry:
    path: ParamPath
    spec: ParamSpec
    policy_key: str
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

    def __post_init__(self) -> None:
        entries = tuple(self.entries)
        paths = [entry.path for entry in entries]
        if len(paths) != len(set(paths)):
            raise ValueError("Host parameter catalog contains duplicate paths")
        object.__setattr__(self,"entries",entries)

    def get(self,path: ParamPath) -> HostParameterEntry | None:
        path = tuple(path)
        return next((entry for entry in self.entries if entry.path == path),None)

    def policy_groups(self) -> Mapping[str,tuple[HostParameterEntry,...]]:
        grouped: dict[str,list[HostParameterEntry]] = {}
        for entry in self.entries:
            grouped.setdefault(entry.policy_key,[]).append(entry)
        return MappingProxyType({key:tuple(members) for key,members in grouped.items()})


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


def build_host_parameter_catalog(
    registries: SLMRegistries,
    *,
    runtime: Any = None,
) -> HostParameterCatalog:
    """Discover registered parameters, including inactive/unselected CGH targets.

    A runtime is optional: without one, settings can still show the complete
    developer-eligible schema. ``available`` only indicates a presently active
    and addressable parameter, *not* host authorization (Patch 03).
    """
    if not isinstance(registries,SLMRegistries):
        raise TypeError("registries must be SLMRegistries")
    if runtime is not None and runtime.registries is not registries:
        raise ValueError("Runtime and catalog must use the same registries")
    template = SLMSectionState.create(registries)
    present = (
        {entry.path:entry.value for entry in runtime.iter_parameters()}
        if runtime is not None else {}
    )
    entries = []
    for parameter in template.iter_parameters():
        spec = parameter.spec
        if not spec.host_exposable:
            continue
        path = parameter.path
        exists = path in present
        entries.append(HostParameterEntry(
            path=path,
            spec=spec,
            policy_key=policy_key_for_path(path,spec),
            present=exists,
            available=(exists and _is_active(runtime.state,path)) if runtime is not None else False,
            value=present[path] if exists else None,
        ))
    return HostParameterCatalog(tuple(entries))
