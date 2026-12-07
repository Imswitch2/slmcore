"""Host override correctness across saved config, manual edits, and Fast mode."""
import pytest

from slmcore import (
    DEFAULT_REGISTRIES, SLMControlMode, SLMDefinition, SLMGeometry,
    SLMIdentity, SLMRuntimeFactory, SLMSectionsDefinition, SLMSession,
    SLMConfigurationService, SLMStartupPreferences, SLMWorkspace,
    SectionSplitLayout,
)
from slmcore.application.host_parameters import (
    build_host_parameter_catalog, HostParameterConflictError,
)
from slmcore.application.startup_preferences import StartupPreferencesState
from slmcore.setup import HostParameterPolicy
from slmcore.workspace import ParameterPolicyStore


FOCAL = ("patterns", "lens_phase", "params", "focal_mm")
PERIOD = ("cgh", "multi_foci", "params", "period_x_px")


def _session(tmp_path, *, authorized=True, policy_store=None, geometry=None, cgh_executor=None):
    definition = SLMDefinition(
        identity=SLMIdentity("slm", "host-test"),
        geometry=geometry or SLMGeometry(width=32, height=24, pixel_size_um=8),
        sections=SLMSectionsDefinition(layout=SectionSplitLayout(n_sections=1)),
    )
    factory = SLMRuntimeFactory(definition=definition, registries=DEFAULT_REGISTRIES)
    store = SLMWorkspace(tmp_path).config_store(definition.identity, DEFAULT_REGISTRIES)
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    preferences = policy_store if policy_store is not None else ParameterPolicyStore(tmp_path)
    if authorized:
        preferences.set_policy(
            catalog.get(FOCAL).policy_key,
            HostParameterPolicy("write", "protected"), catalog=catalog,
        )
    session = SLMSession(
        runtime=factory.create_default(),
        configuration_service=SLMConfigurationService(store=store,runtime_factory=factory),
        runtime_factory=factory,parameter_policy_store=preferences,
        cgh_executor=cgh_executor,
    )
    section = session.runtime.section_keys[0]
    session.apply_section_patch(section, {
        ("patterns", "active"):True,
        ("patterns", "lens_phase", "params", "active"):True,
    })
    return session, section, preferences


def test_host_focal_restores_only_focal_and_keeps_manual_alignment(tmp_path):
    session, section, _prefs = _session(tmp_path)
    assert session.host_parameters.catalog(section)
    with pytest.raises(RuntimeError,match="Load or save"):
        session.host_parameters.apply(section,{FOCAL:180.0},source="ImSwitch / Intermediate")
    session.save_config("sample")
    assert session.host_parameters.get_config(section, FOCAL) == 225.0
    first = session.host_parameters.apply(section,{FOCAL:180.0},source="ImSwitch / Intermediate")
    assert first.effective[FOCAL] == 180.0
    assert first.changed_paths == (FOCAL,)
    assert session.host_parameters.overrides(section)[0].configuration_values[FOCAL] == 225.0
    session.apply_section_patch(section,{("optics", "center_offset_x_px"):2.0})
    session.host_parameters.apply(section,{FOCAL:185.0},source="ImSwitch / Intermediate")
    session.host_parameters.restore_protected(section)
    assert session.runtime.get_section_parameter(section,FOCAL) == 225.0
    assert session.runtime.get_section_parameter(section,("optics", "center_offset_x_px")) == 2.0
    assert not session.host_parameters.overrides(section)


def test_manual_takeover_conflict_and_clears_override(tmp_path):
    session, section, _ = _session(tmp_path)
    session.save_config("sample")
    session.apply_section_patch(section,{FOCAL:230.0})
    with pytest.raises(HostParameterConflictError):
        session.host_parameters.apply(section,{FOCAL:180.0},source="Intermediate")
    assert session.runtime.get_section_parameter(section,FOCAL) == 230.0
    session.host_parameters.apply(section,{FOCAL:180.0},source="Intermediate",allow_unsaved_changes=True)
    assert session.host_parameters.get_config(section,FOCAL) == 225.0
    session.apply_section_patch(section,{FOCAL:190.0})
    assert not session.host_parameters.overrides(section)
    assert session.runtime.get_section_parameter(section,FOCAL) == 190.0


def test_no_permission_and_fast_mode_reject_host_change(tmp_path):
    session, section, _ = _session(tmp_path,authorized=False)
    session.save_config("sample")
    with pytest.raises(PermissionError):
        session.host_parameters.get(section,FOCAL)
    with pytest.raises(PermissionError):
        session.host_parameters.apply(section,{FOCAL:180.0},source="Intermediate")
    session2, section2, _ = _session(tmp_path / "fast")
    session2.save_config("sample")
    session2.set_control_mode(SLMControlMode.FAST_CONFIG)
    with pytest.raises(RuntimeError,match="Fast Config"):
        session2.host_parameters.apply(section2,{FOCAL:180.0},source="Intermediate")
    assert session2.runtime.get_section_parameter(section2,FOCAL) == 225.0


def test_group_write_rejected_before_any_change(tmp_path):
    session, section, prefs = _session(tmp_path)
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    prefs.set_policy(
        catalog.get(PERIOD).policy_key,HostParameterPolicy("write","protected"),catalog=catalog,
    )
    session.save_config("sample")
    with pytest.raises((PermissionError,NotImplementedError)):
        session.host_parameters.apply(section,{PERIOD:10.0},source="experiment")


def test_load_and_save_baselines_are_updated_not_previous_override(tmp_path):
    session, section, _ = _session(tmp_path)
    session.save_config("a")
    session.host_parameters.apply(section,{FOCAL:180},source="Intermediate")
    session.load_config(str(session.current_config_path))
    assert not session.host_parameters.overrides(section)
    assert session.host_parameters.get_config(section,FOCAL) == 225.0
    session.host_parameters.apply(section,{FOCAL:190},source="Intermediate")
    session.save_config("b")
    assert session.host_parameters.get_config(section,FOCAL) == 190.0
    assert not session.host_parameters.overrides(section)


def test_fast_mode_abandons_editor_override_ledger(tmp_path):
    session, section, _ = _session(tmp_path)
    session.save_config("sample")
    session.host_parameters.apply(section,{FOCAL:180.0},source="Intermediate")
    assert session.host_parameters.overrides(section)
    session.set_control_mode(SLMControlMode.FAST_CONFIG)
    assert not session.host_parameters.overrides(section)
    with pytest.raises(RuntimeError,match="Fast Config"):
        session.host_parameters.get(section,FOCAL)
    session.set_control_mode(SLMControlMode.EDITOR)
    assert session.host_parameters.get(section,FOCAL) == 225.0
    assert not session.host_parameters.overrides(section)
