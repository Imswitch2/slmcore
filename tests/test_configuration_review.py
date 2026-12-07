"""Readable configuration review and live-state-only saving."""
import pytest

from slmcore.application.configuration_review import (
    build_configuration_change_report, same_value,
)
from slmcore.setup import HostParameterPolicy
from slmcore.application.host_parameters import build_host_parameter_catalog
from test_host_parameter_service import _session, FOCAL


def _report(session):
    return session.configuration_change_report()


def test_host_override_is_visible_but_not_dirty(tmp_path):
    session, section, _ = _session(tmp_path)
    session.save_config("sample")
    assert not _report(session).dirty
    session.host_parameters.apply(section, {FOCAL:180.0}, source="ImSwitch / Intermediate")
    review = _report(session)
    assert not review.dirty
    assert any(change.temporary and change.previous == "225.0" and
               change.current == "180.0" for change in review.changes)
    session.apply_section_patch(section, {("optics", "center_offset_x_px"): 2.0})
    assert _report(session).dirty
    assert any(not change.temporary for change in _report(session).changes)
    session.host_parameters.restore_protected(section)
    assert _report(session).dirty  # Aligning does not get undone by focal restoration.


def test_protected_manual_edit_is_reviewed_and_restorable(tmp_path):
    session, section, _ = _session(tmp_path)
    session.save_config("baseline")
    session.apply_section_patch(section,{FOCAL:230.0})
    report = _report(session)
    marked = [c for c in report.unexpected_protected if c.path == FOCAL]
    assert len(marked) == 1 and marked[0].can_restore
    with pytest.raises(RuntimeError,match="Protected changes"):
        session.prepare_alignment_save()
    session.restore_manual_protected(section,FOCAL)
    assert session.runtime.get_section_parameter(section,FOCAL) == 225.0
    assert not _report(session).dirty


def test_prepare_alignment_save_restores_only_temporary_protected(tmp_path):
    session, section, _ = _session(tmp_path)
    session.save_config("base")
    session.host_parameters.apply(section,{FOCAL:180.0},source="Intermediate")
    session.apply_section_patch(section,{("optics", "center_offset_y_px"): 3.0})
    report = session.prepare_alignment_save()
    assert report.dirty
    assert session.runtime.get_section_parameter(section,FOCAL) == 225.0
    assert session.runtime.get_section_parameter(section,("optics", "center_offset_y_px")) == 3.0
    metadata = session.save_config("aligned")
    loaded,_ = session._configuration.store.load(metadata.path)
    assert loaded.sections[section].state.get_parameter(FOCAL) == 225.0
    assert not session.configuration_change_report().dirty


def test_target_changes_explicit_and_no_restoration(tmp_path):
    session, section, _ = _session(tmp_path)
    original = session.runtime.create_config()
    changed = session.runtime.create_config()
    target = changed.sections[section].state.cgh.items["multi_foci"]
    target.params.set_param_value("period_x_px",12.0)
    report = build_configuration_change_report(original,changed)
    targets = [change for change in report.changes if change.group == "CGH target"]
    assert any("Multi Foci — Period X (px)" == change.label for change in targets)
    assert all(not change.can_restore for change in targets)


def test_feedback_is_semantic_with_no_raw_details(tmp_path):
    session, section, _ = _session(tmp_path)
    original = session.runtime.create_config()
    modified = session.runtime.create_config()
    section_config = modified.sections[section]
    base_to_dict = section_config.to_dict

    def changed_dict():
        result = base_to_dict()
        result["cgh_session"] = {
            "position_correction":{"massive_array":"NOT USER VISIBLE"},
            "position_active":True,
            "rounds":{},
        }
        return result

    section_config.to_dict = changed_dict
    report = build_configuration_change_report(original,modified)
    summaries = [change for change in report.changes if change.group == "CGH feedback"]
    assert any(change.label == "Position correction changed" for change in summaries)
    assert "NOT USER VISIBLE" not in repr(summaries)
    assert all(not change.can_restore for change in summaries)


def test_prepare_alignment_save_checks_cgh_after_protected_restoration(tmp_path):
    from slmcore import SLMGeometry
    from test_application_session import _Executor

    executor = _Executor()
    session, section, prefs = _session(
        tmp_path, geometry=SLMGeometry(width=64, height=64, pixel_size_um=8),
        cgh_executor=executor,
    )
    wavelength = ("optics", "wavelength_nm")
    catalog = build_host_parameter_catalog(session.runtime.registries)
    prefs.set_policy(catalog.get(wavelength).policy_key,
                     HostParameterPolicy("write", "protected"), catalog=catalog)
    session.apply_section_patch(section, {
        ("cgh", "active"): True,
        ("cgh", "selected_target"): "multi_foci",
    })
    assert session.compute_base_cgh(section)
    executor.complete()
    session.save_config("base")
    session.host_parameters.apply(section, {wavelength: 405}, source="Intermediate")
    assert session.compute_base_cgh(section)
    executor.complete()
    assert session.runtime.get_section_cgh_status(section).result_state.value == "current"

    with pytest.raises(RuntimeError, match="CGH.*not current"):
        session.prepare_alignment_save()
    assert session.runtime.get_section_parameter(section, wavelength) == 488
    assert session.runtime.get_section_cgh_status(section).result_state.value != "current"
    assert not session.host_parameters.overrides(section)

    assert session.compute_base_cgh(section)
    executor.complete()
    session.prepare_alignment_save()
