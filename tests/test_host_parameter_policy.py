"""Workspace-global parameter policies, sparse JSON and default-deny safety."""
import json
import pytest
from slmcore import DEFAULT_REGISTRIES, SLMStartupPreferences
from slmcore.application.host_parameters import build_host_parameter_catalog,HostParameterPolicyResolver
from slmcore.core.engine.section import SLMSectionState,SLMSectionRuntime,SectionGeometry
from slmcore.setup import HostControlPreferences,HostParameterPolicy,HostParameterAccess,HostChangeCategory
from slmcore.workspace import SLMWorkspace,ParameterPolicyStore

FOCAL = ("patterns","lens_phase","params","focal_mm")
PERIOD = ("cgh","multi_foci","params","period_x_px")
COUNT = ("cgh","multi_foci","params","n_foci_y")


def test_one_global_group_policy_and_sparse_serialization():
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    focal = catalog.get(FOCAL).policy_key
    lattice = catalog.get(PERIOD).policy_key
    policy = HostParameterPolicy("write","protected")
    prefs = HostControlPreferences(policies={
        focal:policy,lattice:HostParameterPolicy("read","alignment"),
        "default":HostParameterPolicy(),
    })
    assert set(prefs.policies) == {focal,lattice}
    assert prefs.policy("sec_0",focal) == prefs.policy("other_section",focal) == policy
    assert catalog.get(COUNT).policy_key == lattice
    assert prefs.policy("sec_4",lattice).category is HostChangeCategory.ALIGNMENT
    assert HostControlPreferences.from_value(prefs.to_dict()) == prefs


def test_default_deny_and_inactive_parameters():
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    focal = catalog.get(FOCAL)
    prefs = HostControlPreferences(policies={focal.policy_key:HostParameterPolicy("write")})
    resolver = HostParameterPolicyResolver(catalog,prefs)
    assert not resolver.may_read("sec_0",FOCAL)
    assert resolver.authorized_entries("sec_0") == ()
    assert resolver.authorized_entries("sec_0",include_unavailable=True) == (focal,)
    assert resolver.effective("sec_0",("unknown",)).access is HostParameterAccess.NONE

    state = SLMSectionState.create(DEFAULT_REGISTRIES)
    state.patterns.active = True
    state.patterns.items["lens_phase"].params.set_param_value("active",True)
    runtime = SLMSectionRuntime(geometry=SectionGeometry(key="sec_0",x=0,y=0,width=64,height=64),
                                pixel_size_um=8.0,state=state,registries=DEFAULT_REGISTRIES)
    resolver = HostParameterPolicyResolver(build_host_parameter_catalog(DEFAULT_REGISTRIES,runtime=runtime),prefs)
    assert resolver.may_write("sec_0",FOCAL)
    assert resolver.may_write("sec_9",FOCAL)  # policies are globally identical
    assert not resolver.may_read("sec_0",("optics","wavelength_nm"))


def test_workspace_policy_file_is_sparse_atomic_and_shared(tmp_path):
    workspace = SLMWorkspace(tmp_path)
    store = workspace.parameter_policy_store
    assert workspace.parameter_policy_store is store
    assert not (tmp_path / "parameter_policies.json").exists()
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    key = catalog.get(FOCAL).policy_key
    events = []
    store.subscribe(lambda:events.append(store.preferences.policy("sec_0",key)))
    store.set_policy(key,HostParameterPolicy("write","protected"),catalog=catalog)
    assert len(events) == 1
    data = json.loads((tmp_path/"parameter_policies.json").read_text())
    assert data == {"version":1,"policies":{key:{"access":"write","category":"protected"}}}
    assert ParameterPolicyStore(tmp_path).preferences == store.preferences
    store.set_policy(key,HostParameterPolicy(),catalog=catalog)
    assert json.loads((tmp_path/"parameter_policies.json").read_text())["policies"] == {}
    with pytest.raises(KeyError):
        store.set_policy("param:unregistered",HostParameterPolicy("write"),catalog=catalog)
    assert len(events) == 2


def test_reject_invalid_or_corrupt_policy_json_without_losing_in_memory_state(tmp_path):
    store = ParameterPolicyStore(tmp_path)
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    key = catalog.get(FOCAL).policy_key
    store.set_policy(key,HostParameterPolicy("read"),catalog=catalog)
    (tmp_path / "parameter_policies.json").write_text('{"version":4,"policies":{}}')
    with pytest.raises(ValueError,match="version"):
        store.reload()
    assert store.preferences.policy("sec_0",key).access is HostParameterAccess.READ


def test_setup_json_does_not_serialize_parameter_policies():
    preferences = SLMStartupPreferences.from_dict({"startup_config":"sample.h5", "host_control":{"defaults":{"old":{}}}})
    assert "host_control" not in preferences.to_dict()
    assert preferences.startup_config == "sample.h5"


def test_invalid_policy_payloads():
    with pytest.raises(ValueError): HostParameterPolicy("full","protected")
    with pytest.raises(TypeError): HostParameterPolicy.from_value("write")
    with pytest.raises(ValueError): HostControlPreferences(policies={" ":HostParameterPolicy()})
    with pytest.raises(ValueError): HostControlPreferences.from_value({"sections":{}})


def test_shared_policy_changes_notify_all_live_sessions(tmp_path):
    from test_host_parameter_service import _session
    # Two independent SLM application sessions using the same policy store.
    shared_store = ParameterPolicyStore(tmp_path / "shared")
    session1, section1, store1 = _session(tmp_path / "one",authorized=False,
                                          policy_store=shared_store)
    session2, section2, _unused = _session(tmp_path / "two",authorized=False,
                                          policy_store=shared_store)
    events = []
    from slmcore.application.session import SLMSessionCallbacks
    session2.set_callbacks(SLMSessionCallbacks(
        on_host_parameters_changed=lambda key,event:events.append((key,event.reason)),
    ))
    catalog=build_host_parameter_catalog(DEFAULT_REGISTRIES)
    store1.set_policy(catalog.get(FOCAL).policy_key,HostParameterPolicy("read"),catalog=catalog)
    assert (section2,"policy_changed") in events
    assert session2.parameter_policies.preferences == session1.parameter_policies.preferences
    session2.dispose()
    session1.dispose()
