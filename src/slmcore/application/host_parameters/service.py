"""Authorized host parameter updates and granular configuration restoration.

Only the toolkit-neutral application session owns the override ledger. Qt and
ImSwitch adapters must delegate here rather than patching runtime privately.
Linked CGH geometry edits are intentionally fail-closed until a complete
lattice-lock/soft-FOV restoration transaction is supported.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Mapping

from ...core.engine.state import ParamPath
from ...setup.host_control import HostChangeCategory, HostParameterAccess
from .catalog import build_host_parameter_catalog,registry_signature
from .policy import HostParameterPolicyResolver,HostParameterCapability


class HostParameterConflictError(RuntimeError):
    """A host action would overwrite an unsaved manual change."""


@dataclass(frozen=True)
class HostParameterOverride:
    section_key: str
    policy_key: str
    restoration_key: str
    configuration_values: Mapping[ParamPath,Any]
    effective_values: Mapping[ParamPath,Any]
    source: str

    def __post_init__(self):
        object.__setattr__(self,"configuration_values",MappingProxyType(dict(self.configuration_values)))
        object.__setattr__(self,"effective_values",MappingProxyType(dict(self.effective_values)))


@dataclass(frozen=True)
class HostParameterResult:
    """Committed section update and final, *actual* canonical runtime values."""
    update: Any
    requested: Mapping[ParamPath,Any]
    effective: Mapping[ParamPath,Any]
    changed_paths: tuple[ParamPath,...]
    warnings: tuple[str,...] = ()


@dataclass(frozen=True)
class HostParameterChange:
    """Host-parameter status notification; not a second runtime update."""
    reason: str
    changed_paths: tuple[ParamPath,...] = ()


class HostParameterService:
    """Session-local, default-deny host parameter interface."""

    def __init__(self,session):
        self._session = session
        self._baseline = {}  # section -> saved SLMSectionState
        self._overrides: dict[tuple[str,str],HostParameterOverride] = {}
        self._host_depth = 0
        # Registry metadata is immutable between registry edits and is never
        # tied to a section's current values or the workspace's policies.
        self._definitions = None
        self._definitions_registries = None
        self._definitions_signature = None
        self._initialize_saved_baseline()

    def _initialize_saved_baseline(self):
        path = self._session.current_config_path
        service = self._session._configuration
        if path is not None and service is not None:
            saved,_warnings = service.store.load(path)
            self.saved(saved)

    @property
    def in_host_operation(self):
        return self._host_depth > 0

    def _runtime(self,section_key):
        session = self._session
        session._require_active()
        session._require_section(section_key)
        return session.runtime._get_section(section_key)

    def _schema(self):
        registries = self._session.runtime.registries
        signature = registry_signature(registries)
        if (self._definitions is None or registries is not self._definitions_registries
                or signature != self._definitions_signature):
            definitions = build_host_parameter_catalog(registries)
            self._definitions = definitions
            self._definitions_registries = registries
            self._definitions_signature = signature
        return self._definitions

    def _catalog(self,section_key):
        return self._schema().for_runtime(self._runtime(section_key))

    def capability(self,section_key,path):
        """Cheap path-specific capability; always resolves live availability/policy.

        No full registry schema or section catalog is reconstructed for this
        query. Unknown or unauthorized paths return None. Live parameter
        values are deliberately not part of the capability result.
        """
        runtime = self._runtime(section_key)
        definitions = self._schema()
        definition = definitions.get(tuple(path))
        if definition is None or definition.spec.hidden or not definition.spec.policy_visible \
                or not definition.spec.host_exposable:
            return None
        policy = self._session.parameter_policies.preferences.policy(
            section_key,definition.policy_key,
        )
        if policy.access not in (HostParameterAccess.READ,HostParameterAccess.WRITE):
            return None
        entry = definitions.for_runtime_path(
            runtime,definition.path,include_value=False,
        )
        return HostParameterCapability(
            entry,policy,editor_mode=bool(self._session.editor_writes_allowed),
        )

    def _resolver(self,section_key):
        preference = self._session.parameter_policies.preferences
        return HostParameterPolicyResolver(self._catalog(section_key),preference)

    def catalog(self,section_key,*,include_unavailable=False):
        """List authorized parameters without traversing unexposed runtime fields.

        Most deployments authorize only a few parameters. Policies are read
        afresh and only authorized entries need current section inspection.
        """
        runtime = self._runtime(section_key)
        preferences = self._session.parameter_policies.preferences
        definitions = self._schema()
        result = []
        for definition in definitions.entries:
            spec = definition.spec
            if not spec.host_exposable or not spec.policy_visible or spec.hidden:
                continue
            policy = preferences.policy(section_key,definition.policy_key)
            if policy.access not in (HostParameterAccess.READ,HostParameterAccess.WRITE):
                continue
            entry = definitions.for_runtime_path(runtime,definition.path)
            if include_unavailable or entry.available:
                result.append((entry,policy))
        return tuple(result)

    def get(self,section_key,path):
        if not self._session.editor_writes_allowed:
            raise RuntimeError("Editable host parameter values are unavailable in Fast Config mode")
        path = tuple(path)
        capability = self.capability(section_key,path)
        if capability is None or not capability.can_read:
            raise PermissionError(f"Host cannot read {path!r} in {section_key!r}")
        return self._session.runtime.get_section_parameter(section_key,path)

    def get_config(self,section_key,path):
        path = tuple(path)
        capability = self.capability(section_key,path)
        if capability is None or not capability.permitted_read:
            raise PermissionError(f"Host cannot read {path!r} in {section_key!r}")
        state = self._baseline.get(section_key)
        if state is None:
            raise RuntimeError(f"Section {section_key!r} has no saved configuration baseline")
        return state.get_parameter(path)

    def _check_writable(self,section_key,path,resolver):
        if not self._session.editor_writes_allowed:
            raise RuntimeError("Host parameter writes are unavailable in Fast Config mode")
        entry = resolver.catalog.get(path)
        if not resolver.may_write(section_key,path):
            raise PermissionError(f"Host cannot write {path!r} in {section_key!r}")
        if entry.spec.host_restore_group is not None:
            # The six lattice coordinates do not contain the separate lattice
            # lock state/soft period-FOV intent. Restoring just those values
            # would be lossy. Permission grouping alone (e.g. Zernike) does
            # NOT imply such a coupled write.
            raise NotImplementedError(
                f"Host writes to coupled restoration group {entry.restoration_key!r} "
                "require atomic lock-intent restoration (not yet available)"
            )
        return entry

    def apply(self,section_key,changes: Mapping[ParamPath,Any],*,source: str,
              allow_unsaved_changes: bool=False) -> HostParameterResult:
        """Apply one authorized atomic patch; record override after commit only."""
        source = str(source or "").strip()
        if not source:
            raise ValueError("Host override source must not be empty")
        changes = {tuple(path):value for path,value in dict(changes).items()}
        if not changes:
            raise ValueError("Host update requires at least one parameter")
        resolver = self._resolver(section_key)
        baseline = self._baseline.get(section_key)
        if baseline is None:
            raise RuntimeError("Load or save a configuration before host overrides")
        entries = {}
        previous = {}
        for path in changes:
            entry = self._check_writable(section_key,path,resolver)
            entries[path] = entry
            previous[path] = self._session.runtime.get_section_parameter(section_key,path)
            if (section_key,entry.restoration_key) not in self._overrides:
                saved_value = baseline.get_parameter(path)
                if previous[path] != saved_value and not allow_unsaved_changes:
                    raise HostParameterConflictError(
                        f"{path!r} has an unsaved manual value {previous[path]!r}; "
                        "host takeover requires explicit confirmation"
                    )

        # Check canonicalized effects on a detached candidate *before* commit.
        # Even an apparently independent ParamSpec can acquire new
        # dependencies in a plugin; never discover this after mutating live state.
        candidate = self._runtime(section_key).clone()
        preview = candidate.apply_patch(changes)
        if preview is not None:
            unexpected = set(preview.changed_paths) - set(changes)
            if unexpected:
                raise NotImplementedError(
                    "Host patch has coupled effects requiring grouped restoration: "
                    + repr(sorted(unexpected))
                )

        self._host_depth += 1
        try:
            update = self._session.apply_section_patch(section_key,changes)
        finally:
            self._host_depth -= 1

        final = {
            path:self._session.runtime.get_section_parameter(section_key,path)
            for path in changes
        }
        for path,entry in entries.items():
            token = (section_key,entry.restoration_key)
            saved_value = baseline.get_parameter(path)
            if final[path] == saved_value:
                self._overrides.pop(token,None)
            else:
                self._overrides[token] = HostParameterOverride(
                    section_key=section_key,
                    policy_key=entry.policy_key,
                    restoration_key=entry.restoration_key,
                    configuration_values={path:saved_value},
                    effective_values={path:final[path]},
                    source=source,
                )
        self._notify_change(section_key,update)
        self._emit_status(
            section_key,"host_apply",
            () if update is None else update.changed_paths,
        )
        return HostParameterResult(
            update=update,requested=MappingProxyType(changes),
            effective=MappingProxyType(final),
            changed_paths=() if update is None else tuple(update.changed_paths),
            warnings=() if update is None else tuple(update.warnings),
        )

    def restore(self,section_key,paths):
        """Restore only requested active overrides; unrelated CGH feedback stays."""
        paths = tuple(tuple(path) for path in paths)
        resolver = self._resolver(section_key)
        changes = {}
        tokens = set()
        for path in paths:
            if not resolver.may_write(section_key,path):
                raise PermissionError(f"Host cannot restore {path!r}")
            entry = resolver.catalog.get(path)
            token = (section_key,entry.restoration_key)
            override = self._overrides.get(token)
            if override is None:
                continue
            changes.update(override.configuration_values)
            tokens.add(token)
        if not changes:
            return None
        if not self._session.editor_writes_allowed:
            raise RuntimeError("Cannot restore host overrides in Fast Config mode")
        self._host_depth += 1
        try:
            update = self._session.apply_section_patch(section_key,changes)
        finally:
            self._host_depth -= 1
        for token in tokens:
            self._overrides.pop(token,None)
        self._notify_change(section_key,update)
        self._emit_status(
            section_key,"restore",
            () if update is None else update.changed_paths,
        )
        return update

    def restore_config(self,section_key,paths):
        """Explicitly apply saved configuration values to named host parameters.

        Unlike ``restore`` this is a requested Setup Mode ``config`` value
        source: it works even after a manual edit has taken ownership and
        cleared the temporary-override record. It never restores other fields.
        """
        paths = tuple(tuple(path) for path in paths)
        if not paths:
            return None
        resolver = self._resolver(section_key)
        baseline = self._baseline.get(section_key)
        if baseline is None:
            raise RuntimeError("Load or save a configuration before restoring parameters")
        changes = {}
        tokens = set()
        for path in paths:
            entry = self._check_writable(section_key,path,resolver)
            changes[path] = baseline.get_parameter(path)
            tokens.add((section_key,entry.restoration_key))
        self._host_depth += 1
        try:
            update = self._session.apply_section_patch(section_key,changes)
        finally:
            self._host_depth -= 1
        for token in tokens:
            self._overrides.pop(token,None)
        self._notify_change(section_key,update)
        self._emit_status(
            section_key,"config_restore",
            () if update is None else update.changed_paths,
        )
        return update

    def restore_protected(self,section_key):
        resolver = self._resolver(section_key)
        paths = []
        for (section,key),override in self._overrides.items():
            if section != section_key:
                continue
            for path in override.configuration_values:
                if resolver.effective(section_key,path).category is HostChangeCategory.PROTECTED:
                    paths.append(path)
        return self.restore(section_key,paths)

    def overrides(self,section_key):
        resolver = self._resolver(section_key)
        return tuple(
            override for (section,_),override in self._overrides.items()
            if section == section_key and all(
                resolver.may_read(section_key,path)
                for path in override.configuration_values
            )
        )

    def manual_patch(self,section_key,changed_paths):
        """Manual edits take ownership; linked group would be invalidated."""
        changed = set(map(tuple,changed_paths))
        if not changed:
            return
        resolver = self._resolver(section_key)
        cleared = False
        for path in changed:
            entry = resolver.catalog.get(path)
            if entry is not None:
                cleared = self._overrides.pop((section_key,entry.restoration_key),None) is not None or cleared
        if cleared:
            self._emit_status(section_key,"manual_takeover",changed)

    def loaded(self,config,*,failed_sections=()):
        """Commit baselines for successful sections only; failed loads keep theirs."""
        failed = set(failed_sections)
        for section_key, section in config.sections.items():
            if section_key in failed:
                continue
            self._baseline[section_key] = section.state.clone()
            affected = tuple(token for token in self._overrides if token[0] == section_key)
            for token in affected:
                self._overrides.pop(token,None)
            self._emit_status(section_key,"config_loaded")

    def saved(self,config):
        self._baseline = {
            section:state.state.clone()
            for section,state in config.sections.items()
        }
        affected = {section for section,_ in self._overrides}
        self._overrides.clear()
        for section in sorted(affected):
            self._emit_status(section,"config_saved")

    def fast_mode_activated(self):
        """Compiled frames, not editor parameters, control the SLM in Fast mode."""
        affected = {section for section,_ in self._overrides}
        self._overrides.clear()
        for section in sorted(affected):
            self._emit_status(section,"fast_mode")

    def replaced(self):
        # Standalone topology/runtime replacement cannot retain old parameter
        # paths. Config loads rebind successful baselines subsequently.
        affected = {section for section,_ in self._overrides}
        self._baseline.clear()
        self._overrides.clear()
        for section in sorted(affected):
            self._emit_status(section,"runtime_replaced")

    def local_overrides(self,section_key):
        """Trusted application/UI view, including overrides after permission changes.

        External hosts use ``overrides`` which enforces read authorization.
        """
        return tuple(
            override for (section,_),override in self._overrides.items()
            if section == section_key
        )

    def policy_changed(self):
        """Notify host consumers after a user changes persisted access policy."""
        for section_key in self._session.runtime.section_keys:
            self._emit_status(section_key,"policy_changed")

    def _emit_status(self,section_key,reason,paths=()):
        self._session._notify(
            "on_host_parameters_changed",section_key,
            HostParameterChange(str(reason),tuple(sorted(map(tuple,paths)))),
        )

    def _notify_change(self,section_key,update):
        self._session._notify("on_section_refresh_requested",section_key)
        if update is not None and update.frame_changed:
            self._session.publish_current_frame()
