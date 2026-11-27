"""Patch 06 host-ledger notifications are toolkit independent."""

from slmcore.application.session import SLMSessionCallbacks
from test_host_parameter_service import _session, FOCAL


def test_host_change_events_cover_apply_manual_takeover_restore_and_save(tmp_path):
    session,section,_ = _session(tmp_path)
    session.save_config("sample")
    events = []
    session.set_callbacks(SLMSessionCallbacks(
        on_host_parameters_changed=lambda key,event:events.append((key,event)),
    ))
    session.host_parameters.apply(section,{FOCAL:180.0},source="Intermediate")
    assert events[-1][0] == section
    assert events[-1][1].reason == "host_apply"
    assert events[-1][1].changed_paths == (FOCAL,)

    session.apply_section_patch(section,{FOCAL:190.0})
    assert events[-1][1].reason == "manual_takeover"
    assert session.host_parameters.overrides(section) == ()

    session.host_parameters.apply(section,{FOCAL:200.0},source="Intermediate",allow_unsaved_changes=True)
    session.host_parameters.restore_protected(section)
    assert events[-1][1].reason == "restore"
    session.host_parameters.apply(section,{FOCAL:180.0},source="Intermediate")
    session.save_config("new")
    assert events[-1][1].reason == "config_saved"
    assert session.host_parameters.overrides(section) == ()


def test_local_marker_snapshot_is_not_hidden_by_revoke(tmp_path):
    session,section,prefs = _session(tmp_path)
    session.save_config("sample")
    session.host_parameters.apply(section,{FOCAL:180.0},source="Intermediate")
    from slmcore.setup import HostParameterPolicy
    from slmcore.application.host_parameters import build_host_parameter_catalog
    catalog=build_host_parameter_catalog(session.runtime.registries)
    prefs.set_host_control_default(catalog.get(FOCAL).policy_key,
                                   HostParameterPolicy("none","protected"),catalog=catalog)
    assert session.host_parameters.overrides(section) == ()
    assert len(session.host_parameters.local_overrides(section)) == 1


def test_explicit_config_source_restores_manual_changes_without_override(tmp_path):
    session,section,_ = _session(tmp_path)
    session.save_config("sample")
    session.apply_section_patch(section,{FOCAL:230.0})
    assert session.host_parameters.overrides(section) == ()
    update = session.host_parameters.restore_config(section,(FOCAL,))
    assert update is not None
    assert session.runtime.get_section_parameter(section,FOCAL) == 225.0
    assert session.host_parameters.overrides(section) == ()


def test_host_policy_change_notifies_consumers(tmp_path):
    session,section,_ = _session(tmp_path)
    events = []
    session.set_callbacks(SLMSessionCallbacks(
        on_host_parameters_changed=lambda key,event:events.append((key,event)),
    ))
    session.host_parameters.policy_changed()
    assert events == [(section,events[0][1])]
    assert events[0][1].reason == "policy_changed"
