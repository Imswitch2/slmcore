"""Patch 07bis: classification independent of external access, readable review."""
from slmcore import DEFAULT_REGISTRIES
from slmcore.application.configuration_review import build_configuration_change_report
from slmcore.application.host_parameters import (
    HostParameterPolicyResolver, build_host_parameter_catalog,
)
from slmcore.setup import HostControlPreferences, HostParameterPolicy
from slmcore.core.engine.section.presentation import SectionPresentation
from test_host_parameter_service import _session


LINEAR_X = ("patterns", "linear_phase", "params", "period_x")
LINEAR_ACTIVE = ("patterns", "linear_phase", "params", "active")
PUPIL = ("optics", "pupil_radius_px")
FOCAL = ("patterns", "lens_phase", "params", "focal_mm")


def test_access_and_category_are_independent_even_when_access_was_saved():
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    assert not catalog.get(LINEAR_ACTIVE).spec.host_exposable
    policy = HostParameterPolicy("write", "protected")  # legacy or external preference
    prefs = HostControlPreferences(defaults={catalog.get(LINEAR_ACTIVE).policy_key:policy})
    resolver = HostParameterPolicyResolver(catalog, prefs)
    assert resolver.effective("section_0", LINEAR_ACTIVE).category.value == "protected"
    assert not resolver.may_read("section_0", LINEAR_ACTIVE)
    assert not resolver.may_write("section_0", LINEAR_ACTIVE)
    assert catalog.get(LINEAR_ACTIVE).policy_key in catalog.policy_groups()


def test_builtin_pattern_parameters_are_eligible_but_default_deny():
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    for name in DEFAULT_REGISTRIES.patterns:
        for entry in catalog.entries:
            if entry.path[:2] == ("patterns", name) and entry.path[-1] != "active":
                assert entry.spec.host_exposable, entry.path
    for path in (PUPIL, ("corrections", "apply_twopi_value"),
                 ("optics", "wavelength_nm")):
        assert catalog.get(path).spec.host_exposable
    resolver = HostParameterPolicyResolver(catalog, HostControlPreferences())
    assert resolver.authorized_entries("section_0",include_unavailable=True) == ()


def test_semantic_labels_and_section_titles_and_protection(tmp_path):
    session, section, _ = _session(tmp_path)
    saved = session.runtime.create_config()
    live = session.runtime.create_config()
    live.sections[section].presentation = SectionPresentation(title="405 multifoci")
    live.sections[section].state.set_parameter(FOCAL, 210.0)
    live.sections[section].state.set_parameter(LINEAR_X, 30)
    live.sections[section].state.set_parameter(PUPIL, 10)
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    prefs = HostControlPreferences(defaults={
        catalog.get(PUPIL).policy_key:HostParameterPolicy("none","protected"),
        catalog.get(LINEAR_X).policy_key:HostParameterPolicy("none","alignment"),
    })
    report = build_configuration_change_report(saved,live,preferences=prefs)
    by_path = {change.path:change for change in report.changes if change.path}
    assert by_path[FOCAL].label == "Focal (mm)"
    assert by_path[LINEAR_X].label == "Linear Phase — Period X"
    assert by_path[PUPIL].label == "Pupil Radius (px)"
    assert by_path[PUPIL].category == "protected" and by_path[PUPIL].can_restore
    assert by_path[LINEAR_X].category == "alignment"
    assert by_path[PUPIL].section_title == "405 multifoci"
    assert all("/items/" not in c.label and "_px" not in c.label for c in report.changes)


def test_non_host_exposable_ordinary_parameter_still_gets_protected_review(tmp_path):
    session, section, _ = _session(tmp_path)
    saved = session.runtime.create_config()
    live = session.runtime.create_config()
    live.sections[section].state.set_parameter(LINEAR_ACTIVE, True)
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    prefs = HostControlPreferences(defaults={
        catalog.get(LINEAR_ACTIVE).policy_key:HostParameterPolicy("none","protected"),
    })
    report = build_configuration_change_report(saved,live,preferences=prefs)
    change = next(c for c in report.changes if c.path == LINEAR_ACTIVE)
    assert change.category == "protected"
    assert change.can_restore  # Manual save review (not a host command).
    assert change.host_source is None


def test_manual_protected_restore_does_not_require_host_access(tmp_path):
    session, section, preferences = _session(tmp_path)
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    preferences.set_host_control_default(
        catalog.get(LINEAR_ACTIVE).policy_key,
        HostParameterPolicy("none", "protected"), catalog=catalog,
    )
    session.save_config("baseline")
    session.apply_section_patch(section, {LINEAR_ACTIVE: True})
    report = session.configuration_change_report()
    change = next(change for change in report.changes if change.path == LINEAR_ACTIVE)
    assert change.category == "protected" and change.can_restore
    assert not catalog.get(LINEAR_ACTIVE).spec.host_exposable
    session.restore_manual_protected(section, LINEAR_ACTIVE)
    assert not session.runtime.get_section_parameter(section, LINEAR_ACTIVE)
    assert not session.configuration_change_report().dirty
