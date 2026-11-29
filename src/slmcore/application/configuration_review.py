"""Semantic, toolkit-neutral review of the *live* configuration against a saved file.

This deliberately does not replace the storage layer's lossless HDF5 diff.
CGH computation internals are never shown in the user-facing review.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

import numpy as np

from ..setup.host_control import HostChangeCategory, HostControlPreferences
from .host_parameters.catalog import build_host_parameter_catalog
from .parameter_labels import parameter_display_name, path_display_name
from ..core.engine.parameters.spec import make_display_name


def same_value(a: Any, b: Any) -> bool:
    """Compare persisted scalars, mappings and arrays without ambiguous numpy truth."""
    if isinstance(a, np.ndarray) or isinstance(b, np.ndarray):
        return bool(np.array_equal(a, b, equal_nan=True)) if (
            np.issubdtype(np.asarray(a).dtype, np.number)
            and np.issubdtype(np.asarray(b).dtype, np.number)
        ) else bool(np.array_equal(a, b))
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        return a.keys() == b.keys() and all(same_value(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(same_value(x, y) for x, y in zip(a, b))
    try:
        result = a == b
        return bool(result) if not isinstance(result, np.ndarray) else bool(np.all(result))
    except (TypeError, ValueError):
        return False


def short_value(value: Any) -> str:
    if isinstance(value, np.ndarray):
        return f"array {value.shape}"  # Never print CGH arrays or matrices.
    if isinstance(value, Mapping):
        return f"{len(value)} entries" if value else "none"
    if isinstance(value, (list, tuple)):
        if not value:
            return "none"
        return str(value) if len(value) <= 6 else f"{len(value)} values"
    if value is None:
        return "none"
    return str(value)


def _walk(before: Any, after: Any, prefix=()):
    if isinstance(before, Mapping) and isinstance(after, Mapping):
        for key in sorted(before.keys() | after.keys()):
            if key not in before or key not in after:
                yield prefix + (str(key),), before.get(key), after.get(key)
            else:
                yield from _walk(before[key], after[key], prefix + (str(key),))
    elif not same_value(before, after):
        yield prefix, before, after


def _canonical(state_path):
    if len(state_path) > 2 and state_path[1] == "items":
        return (state_path[0],) + state_path[2:]
    return state_path


@dataclass(frozen=True)
class ConfigurationChange:
    section: str
    group: str
    label: str
    previous: str
    current: str
    category: str = "normal"
    path: tuple[str, ...] | None = None
    host_source: str | None = None
    can_restore: bool = False
    section_title: str | None = None

    @property
    def temporary(self) -> bool:
        return self.host_source is not None


@dataclass(frozen=True)
class ConfigurationChangeReport:
    changes: tuple[ConfigurationChange, ...] = ()
    compiled_frame_changed: bool = False

    @property
    def dirty(self) -> bool:
        return any(not item.temporary for item in self.changes) or (
            self.compiled_frame_changed and not any(item.temporary for item in self.changes)
        )

    @property
    def unexpected_protected(self) -> tuple[ConfigurationChange, ...]:
        return tuple(item for item in self.changes if item.category == "protected" and not item.temporary)


def build_configuration_change_report(
    saved, live, *, overrides: Iterable[Any] = (),
    preferences: HostControlPreferences | None = None,
) -> ConfigurationChangeReport:
    """Compare full configs while suppressing derived CGH/array diagnostics.

    Temporary host changes remain visible but do not by themselves mark a
    configuration dirty. User changes to other fields remain visible even if
    they were made after a host override.
    """
    prefs = preferences or HostControlPreferences()
    catalog = build_host_parameter_catalog(live.sections[next(iter(live.sections))].state.registries) if live.sections else None
    override_by_path = {
        (override.section_key, tuple(path)): override
        for override in overrides for path in override.configuration_values
    }
    changes = []
    titles = {
        key: (
            item.presentation.title
            or (saved.sections[key].presentation.title if key in saved.sections else None)
            or f"Section {index + 1}"
        )
        for index, (key, item) in enumerate(sorted(live.sections.items()))
    }

    def add(section, group, label, old, new, *, path=None):
        if same_value(old, new):
            return
        canonical = None if path is None else tuple(path)
        override = override_by_path.get((section, canonical))
        category = "normal"
        can_restore = False
        if catalog and canonical is not None:
            entry = catalog.get(canonical)
            if entry is not None and entry.spec.policy_visible and not entry.spec.hidden:
                category = prefs.policy(section, entry.policy_key).category.value
                can_restore = (
                    category == HostChangeCategory.PROTECTED.value
                    and group not in ("CGH target", "CGH feedback")
                )
        changes.append(ConfigurationChange(
            section, group, label, short_value(old), short_value(new),
            category, canonical, None if override is None else override.source,
            can_restore and override is None, titles.get(section, section),
        ))

    for section in sorted(saved.sections.keys() | live.sections.keys()):
        if section not in saved.sections or section not in live.sections:
            add(section, "Section", "Section definition", section in saved.sections, section in live.sections)
            continue
        old = saved.sections[section].to_dict()
        new = live.sections[section].to_dict()
        old_state, new_state = old["state"], new["state"]
        for path, previous, current in _walk(old_state, new_state):
            if path[0] == "cgh":
                if path[1:2] == ("selected_target",):
                    add(
                        section, "CGH target", "Selected target",
                        make_display_name(previous) if isinstance(previous,str) else previous,
                        make_display_name(current) if isinstance(current,str) else current,
                        path=("cgh","selected_target"),
                    )
                elif len(path) >= 4 and path[1] == "items":
                    target = path[2]
                    canonical = _canonical(path)
                    name = parameter_display_name(canonical,catalog) if canonical[-1] not in ("lock_state",) else path_display_name(path)
                    add(section, "CGH target", name, previous, current, path=canonical)
                else:
                    add(section, "CGH target", path_display_name(path), previous, current)
            else:
                canonical = _canonical(path)
                label = parameter_display_name(canonical,catalog) if catalog and catalog.get(canonical) else path_display_name(path)
                add(section, "Parameters", label, previous, current, path=canonical)

        old_cgh, new_cgh = old.get("cgh_session"), new.get("cgh_session")
        if not same_value(old_cgh, new_cgh):
            old_cgh = old_cgh or {}
            new_cgh = new_cgh or {}
            if not same_value(
                (old_cgh.get("position_correction"), old_cgh.get("position_reference_round")),
                (new_cgh.get("position_correction"), new_cgh.get("position_reference_round")),
            ):
                add(section, "CGH feedback", "Position correction changed", "previous", "updated")
            if old_cgh.get("position_active",False) != new_cgh.get("position_active",False):
                label = ("Position correction enabled" if new_cgh.get("position_active")
                         else "Position correction disabled")
                add(section, "CGH feedback", label, "previous", "updated")

            def intensity_content(snapshot):
                return (
                    snapshot.get("intensity_analysis_params"),
                    {key:(record.get("intensities"),record.get("adaptation"),
                           (record.get("evaluation") or {}).get("intensity_analysis"))
                     for key,record in (snapshot.get("rounds") or {}).items()},
                )

            if not same_value(intensity_content(old_cgh),intensity_content(new_cgh)):
                add(section, "CGH feedback", "Intensity correction changed", "previous", "updated")
        for field, label in (
            ("geometry", "Section geometry"), ("presentation", "Section presentation"),
            ("calibration", "Section calibration"),
            ("fov_correction", "FOV correction selection"),
            ("correction_snapshot", "Correction snapshot"),
        ):
            if not same_value(old[field], new[field]):
                add(section, "Other", label, "previous", "updated")

    frame_changed = not same_value(saved.final_eightbit, live.final_eightbit)
    # A compiled frame is derived from parameters and can change with an
    # intentional host-only focal override. It is not a second user edit.
    return ConfigurationChangeReport(tuple(changes), frame_changed)
