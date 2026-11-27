from dataclasses import replace
import json

import pytest

from slmcore import DEFAULT_REGISTRIES,SLMStartupPreferences,save_slm_startup_preferences,SLMDefinition,SLMIdentity,SLMGeometry,SLMSectionsDefinition,SectionSplitLayout
from slmcore.application.host_parameters import build_host_parameter_catalog,HostParameterPolicyResolver
from slmcore.application.startup_preferences import StartupPreferencesState
from slmcore.core.engine.section import SLMSectionState,SLMSectionRuntime,SectionGeometry
from slmcore.setup import HostControlPreferences,HostParameterPolicy,HostParameterAccess,HostChangeCategory


FOCAL = ("patterns","lens_phase","params","focal_mm")
PERIOD_X = ("cgh","multi_foci","params","period_x_px")
N_FOCI_Y = ("cgh","multi_foci","params","n_foci_y")


def test_preference_roundtrip_and_inherited_group_policy():
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    focal = catalog.get(FOCAL).policy_key
    lattice = catalog.get(PERIOD_X).policy_key
    policy = HostParameterPolicy("write","protected")
    prefs = HostControlPreferences(
        defaults={focal:policy,lattice:HostParameterPolicy("read","protected")},
        sections={"sec_1":{lattice:HostParameterPolicy("none","alignment")}},
    )
    restored = HostControlPreferences.from_value(prefs.to_dict())
    assert restored == prefs
    assert prefs.policy("sec_0",focal) == policy
    assert prefs.policy("sec_0",lattice).access is HostParameterAccess.READ
    assert prefs.policy("sec_1",lattice).access is HostParameterAccess.NONE
    assert prefs.policy("sec_1",focal) == policy
    assert catalog.get(N_FOCI_Y).policy_key == lattice
    assert prefs.policy("sec_0",catalog.get(N_FOCI_Y).policy_key).access is HostParameterAccess.READ
    assert policy.category is HostChangeCategory.PROTECTED


def test_default_deny_missing_or_unknown_and_no_permission_to_inactive():
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    focal = catalog.get(FOCAL)
    stored_unknown = "param:plug_in/not_yet_installed/params/a"
    prefs = HostControlPreferences(defaults={
        focal.policy_key:HostParameterPolicy("write","protected"),
        stored_unknown:HostParameterPolicy("write","alignment"),
    })
    resolver = HostParameterPolicyResolver(catalog,prefs)
    assert resolver.effective("sec_0",("unknown",)).access is HostParameterAccess.NONE
    assert not resolver.may_read("sec_0",FOCAL)  # catalog without active runtime
    assert not resolver.may_write("sec_0",FOCAL)
    assert resolver.authorized_entries("sec_0") == ()
    assert resolver.authorized_entries("sec_0",include_unavailable=True) == (focal,)
    assert HostControlPreferences.from_value(prefs.to_dict()).defaults[stored_unknown].access is HostParameterAccess.WRITE


def test_enabled_runtime_policy_and_section_override():
    state = SLMSectionState.create(DEFAULT_REGISTRIES)
    state.patterns.active = True
    state.patterns.items["lens_phase"].params.set_param_value("active",True)
    runtime = SLMSectionRuntime(
        geometry=SectionGeometry(key="sec_0",x=0,y=0,width=64,height=64),
        pixel_size_um=8.0,state=state,registries=DEFAULT_REGISTRIES,
    )
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES,runtime=runtime)
    key = catalog.get(FOCAL).policy_key
    preferences = HostControlPreferences(
        defaults={key:HostParameterPolicy("read","normal")},
        sections={"sec_1":{key:HostParameterPolicy("write","protected")}},
    )
    resolver = HostParameterPolicyResolver(catalog,preferences)
    assert resolver.may_read("sec_0",FOCAL) and not resolver.may_write("sec_0",FOCAL)
    assert resolver.may_write("sec_1",FOCAL)
    assert not resolver.may_read("sec_1",("optics","wavelength_nm"))


def test_preferences_persist_through_setup_file_and_keep_old_fields(tmp_path):
    path = tmp_path / "setup.json"
    definition = SLMDefinition(
        identity=SLMIdentity("slm","SER-01"),
        geometry=SLMGeometry(width=100,height=50,pixel_size_um=8.0),
        sections=SLMSectionsDefinition(layout=SectionSplitLayout(n_sections=2,axis="x")),
    )
    path.write_text(json.dumps({
        "definition":definition.to_dict(),
        "startup_preferences":{"startup_config":"original.h5"},
        "host_note":"intact",
    }),encoding="utf-8")
    from slmcore.setup import load_slm_setup_file
    _,_,baseline = load_slm_setup_file(path)
    assert baseline.host_control == HostControlPreferences()
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    policy_key = catalog.get(FOCAL).policy_key
    saved = SLMStartupPreferences.from_dict({
        **baseline.to_dict(),
        "host_control":{"defaults":{policy_key:{"access":"write","category":"protected"}},
                        "sections":{}},
    })
    save_slm_startup_preferences(path,saved)
    _,_,loaded = load_slm_setup_file(path)
    assert loaded == saved
    assert json.loads(path.read_text())["host_note"] == "intact"
    assert json.loads(path.read_text())["startup_preferences"]["startup_config"] == "original.h5"


def test_startup_preference_state_uses_validated_catalog_and_atomic_callback():
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    key = catalog.get(FOCAL).policy_key
    updates = []
    state = StartupPreferencesState(SLMStartupPreferences(),updates.append)
    state.set_host_control_default(key,HostParameterPolicy("read","normal"),catalog=catalog)
    state.set_host_control_override("sec_1",key,HostParameterPolicy("write","protected"),catalog=catalog)
    assert state.host_control().policy("sec_0",key).access is HostParameterAccess.READ
    assert state.host_control().policy("sec_1",key).access is HostParameterAccess.WRITE
    assert len(updates) == 2
    state.set_host_control_override("sec_1",key,None,catalog=catalog)
    assert state.host_control().policy("sec_1",key).access is HostParameterAccess.READ
    with pytest.raises(KeyError,match="Unknown"):
        state.set_host_control_default("param:never/declared",HostParameterPolicy("write"),catalog=catalog)
    assert len(updates) == 3
    state.set_host_control_default(key,None,catalog=catalog)
    assert state.host_control().policy("sec_1",key).access is HostParameterAccess.NONE


def test_invalid_preference_fields_are_rejected():
    with pytest.raises(ValueError):
        HostParameterPolicy("full","protected")
    with pytest.raises(ValueError):
        HostParameterPolicy("write","unprotected")
    with pytest.raises(TypeError):
        HostParameterPolicy.from_value("write")
    with pytest.raises(ValueError):
        HostControlPreferences(defaults={" ":HostParameterPolicy()})
    with pytest.raises(TypeError):
        HostControlPreferences.from_value({"sections":[]})


def test_bulk_host_policy_edit_is_atomic_and_preserves_unknown_saved_entries():
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    focal_key = catalog.get(FOCAL).policy_key
    unknown_key = "param:missing_plugin/control/params/x"
    updates = []
    existing = HostControlPreferences(defaults={
        unknown_key: HostParameterPolicy("write", "protected"),
    })
    state = StartupPreferencesState(
        SLMStartupPreferences(host_control=existing), updates.append,
    )
    state.set_host_control(HostControlPreferences(defaults={
        unknown_key:existing.defaults[unknown_key],
        focal_key:HostParameterPolicy("write","protected"),
    },sections={"sec_1":{focal_key:HostParameterPolicy("read","normal")}}),
        catalog=catalog,section_keys=("sec_0","sec_1"),
    )
    assert len(updates) == 1
    assert state.host_control().defaults[unknown_key] == existing.defaults[unknown_key]
    with pytest.raises(KeyError):
        state.set_host_control(HostControlPreferences(defaults={
            unknown_key:HostParameterPolicy("read","protected"),
        }),catalog=catalog,section_keys=("sec_0","sec_1"))
    assert len(updates) == 1
