"""Fail-closed permission queries over the read-only host parameter catalog."""
from __future__ import annotations

from dataclasses import dataclass

from ...setup.host_control import (
    HostControlPreferences,HostParameterAccess,HostParameterPolicy,
)
from .catalog import HostParameterCatalog,HostParameterEntry


@dataclass(frozen=True)
class HostParameterPolicyResolver:
    catalog: HostParameterCatalog
    preferences: HostControlPreferences

    def __post_init__(self) -> None:
        if not isinstance(self.catalog,HostParameterCatalog):
            raise TypeError("catalog must be a HostParameterCatalog")
        if not isinstance(self.preferences,HostControlPreferences):
            raise TypeError("preferences must be a HostControlPreferences")

    def effective(self,section_key: str,path: tuple[str,...]) -> HostParameterPolicy:
        entry = self.catalog.get(tuple(path))
        if entry is None or entry.spec.hidden or not entry.spec.policy_visible:
            return HostParameterPolicy()  # Hidden/unknown entries stay Normal and deny-only.
        return self.preferences.policy(section_key,entry.policy_key)

    def may_read(self,section_key: str,path: tuple[str,...]) -> bool:
        entry = self.catalog.get(tuple(path))
        return bool(entry is not None and entry.spec.host_exposable and entry.spec.policy_visible and not entry.spec.hidden and entry.available and
                    self.effective(section_key,path).access in
                    (HostParameterAccess.READ,HostParameterAccess.WRITE))

    def may_write(self,section_key: str,path: tuple[str,...]) -> bool:
        entry = self.catalog.get(tuple(path))
        return bool(entry is not None and entry.spec.host_exposable and entry.spec.policy_visible and not entry.spec.hidden and entry.available and
                    self.effective(section_key,path).access is HostParameterAccess.WRITE)

    def authorized_entries(
        self,section_key: str,*,include_unavailable: bool = False,
    ) -> tuple[HostParameterEntry,...]:
        """Only opt-in metadata; inactive items may be listed but not accessed."""
        return tuple(entry for entry in self.catalog.entries
                     if entry.spec.host_exposable and entry.spec.policy_visible and not entry.spec.hidden and (include_unavailable or entry.available)
                     and self.effective(section_key,entry.path).access
                     in (HostParameterAccess.READ,HostParameterAccess.WRITE))


@dataclass(frozen=True)
class HostParameterCapability:
    """Effective, *current* permission and availability for one parameter.

    Unlike a cached schema entry, this result reflects the section's present
    topology and the latest workspace policy at the time of the query.
    """
    entry: HostParameterEntry
    policy: HostParameterPolicy
    editor_mode: bool = True

    @property
    def permitted_read(self) -> bool:
        """Host authorization, independent of the current Editor/Fast mode."""
        spec = self.entry.spec
        return bool(spec.host_exposable and spec.policy_visible and not spec.hidden
                    and self.entry.available and self.policy.access in
                    (HostParameterAccess.READ,HostParameterAccess.WRITE))

    @property
    def writable_in_editor(self) -> bool:
        """Whether a write is supported when Editor mode is active."""
        # Linked lattice geometry still lacks a reversible atomic host update.
        return bool(self.permitted_read and self.policy.access is HostParameterAccess.WRITE
                    and self.entry.spec.host_restore_group is None)

    @property
    def can_read(self) -> bool:
        """Whether the effective live parameter can currently be read."""
        return self.editor_mode and self.permitted_read

    @property
    def can_write(self) -> bool:
        """Whether a host write is currently possible before runtime validation."""
        return self.editor_mode and self.writable_in_editor
