"""Application-facing observation-plane catalog service."""

from __future__ import annotations

from ..workspace.observation_plane_store import ObservationPlaneDefinition, ObservationPlaneStore


class ObservationPlaneService:
    """Shared live selection and persistent catalog for one optical setup."""

    def __init__(self, store: ObservationPlaneStore | None = None) -> None:
        self._store = None
        self._listeners = []
        self._catalog_listeners = []
        self._active_operations = set()
        self._generation = 0
        self._active = None
        self._known = ()
        self.store = store

    @property
    def store(self):
        return self._store

    @store.setter
    def store(self, store):
        if store is self._store:
            return
        self._check_guards()
        if self._store is not None:
            self._store.remove_listener(self._catalog_changed)
            self._store.remove_validator(self._validate_catalog)
        self._store = store
        if store is not None:
            store.add_listener(self._catalog_changed)
            store.add_validator(self._validate_catalog)
        self._catalog_changed()

    @property
    def active_plane(self):
        return None if self._active is None else self._active[0]

    @property
    def active_identity(self):
        return self._active

    @property
    def selection_generation(self):
        return self._generation

    def subscribe_selection_changed(self, callback):
        if callback not in self._listeners:
            self._listeners.append(callback)

    def unsubscribe_selection_changed(self, callback):
        if callback in self._listeners:
            self._listeners.remove(callback)

    def subscribe_catalog_changed(self, callback):
        if callback not in self._catalog_listeners:
            self._catalog_listeners.append(callback)

    def unsubscribe_catalog_changed(self, callback):
        if callback in self._catalog_listeners:
            self._catalog_listeners.remove(callback)

    def set_operation_active(self, owner, active: bool):
        if active:
            self._active_operations.add(owner)
        else:
            self._active_operations.discard(owner)

    def _check_guards(self):
        if self._active_operations:
            raise RuntimeError("Cannot change observation plane during automatic feedback")

    def _set_identity(self, identity):
        if identity == self._active:
            return False
        self._active = identity
        self._generation += 1
        for callback in tuple(self._listeners):
            callback(self.active_plane)
        return True

    def select(self, name):
        name = str(name or "").strip() or None
        definition = None if name is None else self.get(name)
        identity = None if definition is None else (definition.name, definition.created_at)
        if identity == self._active:
            return False
        self._check_guards()
        return self._set_identity(identity)

    def _validate_catalog(self, definitions):
        if not self._known and definitions:
            self._check_guards()
        if self._active is not None:
            new = definitions.get(self.active_plane)
            if new is None or new.created_at != self._active[1] or new.default_pixel_size_um != self.get(self.active_plane).default_pixel_size_um:
                self._check_guards()

    def _catalog_changed(self):
        old = self._known
        self._known = self.list()
        if bool(old) != bool(self._known) and self._active is None and len(self._known) != 1:
            self._generation += 1
        identities = {(p.name, p.created_at) for p in self._known}
        if self._active not in identities:
            identity = next(iter(identities)) if not old and len(identities) == 1 else None
            self._set_identity(identity)
        elif self._active is not None:
            previous = next((p for p in old if p.name == self.active_plane), None)
            current = self.get(self.active_plane)
            if previous is not None and previous.default_pixel_size_um != current.default_pixel_size_um:
                self._generation += 1
        for callback in tuple(self._catalog_listeners):
            callback()

    def dispose(self):
        if self._store is not None:
            self._store.remove_listener(self._catalog_changed)
            self._store.remove_validator(self._validate_catalog)
        self._listeners.clear()
        self._catalog_listeners.clear()
        self._active_operations.clear()

    def list(self) -> tuple[ObservationPlaneDefinition, ...]:
        return () if self.store is None else self.store.list()

    def get(self, name: str) -> ObservationPlaneDefinition:
        if self.store is None:
            raise KeyError(f'Observation plane "{str(name or "").strip()}" is not defined.')
        return self.store.get(name)

    def add(self, definition: ObservationPlaneDefinition) -> ObservationPlaneDefinition:
        return self._require_store().add(definition)

    def update(self, observation_plane_name: str, **changes) -> ObservationPlaneDefinition:
        return self._require_store().update(observation_plane_name, **changes)

    def delete(self, name: str) -> ObservationPlaneDefinition:
        return self._require_store().delete(name)

    def _require_store(self) -> ObservationPlaneStore:
        if self.store is None:
            raise RuntimeError("Observation-plane storage is not configured")
        return self.store


__all__ = ["ObservationPlaneService"]
