"""Shared permission policies and independent restoration transactions."""
import pytest

from slmcore import DEFAULT_REGISTRIES
from slmcore.application.host_parameters import build_host_parameter_catalog
from slmcore.core.engine.parameters import ParamSpec
from slmcore.setup import HostParameterPolicy
from test_host_parameter_service import _session

ZERN_A = ("aberrations","zernike","params","defocus")
ZERN_B = ("aberrations","zernike","params","astig_vert")
PERIOD = ("cgh","multi_foci","params","period_x_px")


def test_shared_zernike_policy_but_independent_restoration_key():
    catalog=build_host_parameter_catalog(DEFAULT_REGISTRIES)
    a,b=catalog.get(ZERN_A),catalog.get(ZERN_B)
    assert a.policy_key == b.policy_key
    assert a.restoration_key != b.restoration_key
    assert a.spec.host_restore_group is None
    assert len(catalog.policy_groups()[a.policy_key]) == 10


def test_lattice_policy_and_restoration_explicitly_coupled():
    catalog=build_host_parameter_catalog(DEFAULT_REGISTRIES)
    a=catalog.get(PERIOD)
    b=catalog.get(("cgh","multi_foci","params","n_foci_x"))
    assert a.policy_key == b.policy_key
    assert a.restoration_key == b.restoration_key
    assert a.spec.host_restore_group == "lattice_geometry"
    assert a.restoration_key != catalog.get(("cgh","multi_foci_vector","params","period_x_px")).restoration_key
    with pytest.raises(ValueError,match="host_restore_group"):
        ParamSpec(0,int,host_restore_group="geometry")


def test_two_zernike_coefficients_can_be_overridden_and_restored_separately(tmp_path):
    session,section,policies=_session(tmp_path)
    catalog=build_host_parameter_catalog(DEFAULT_REGISTRIES)
    policies.set_policy(catalog.get(ZERN_A).policy_key,HostParameterPolicy("write","protected"),catalog=catalog)
    session.apply_section_patch(section,{
        ("aberrations","active"):True,
    })
    session.save_config("sample")
    service=session.host_parameters
    service.apply(section,{ZERN_A:0.25},source="ImSwitch")
    service.apply(section,{ZERN_B:0.17},source="ImSwitch")
    overrides=service.local_overrides(section)
    assert len(overrides) == 2
    assert len({o.policy_key for o in overrides}) == 1
    assert len({o.restoration_key for o in overrides}) == 2
    service.restore(section,[ZERN_A])
    assert service._session.runtime.get_section_parameter(section,ZERN_A) == 0.0
    assert service._session.runtime.get_section_parameter(section,ZERN_B) == 0.17
    assert len(service.local_overrides(section)) == 1
    service.restore_protected(section)
    assert service._session.runtime.get_section_parameter(section,ZERN_B) == 0.0
    assert service.local_overrides(section) == ()


def test_manual_edit_invalidates_only_affected_zernike_override(tmp_path):
    session,section,policies=_session(tmp_path)
    catalog=build_host_parameter_catalog(DEFAULT_REGISTRIES)
    policies.set_policy(catalog.get(ZERN_A).policy_key,HostParameterPolicy("write","protected"),catalog=catalog)
    session.apply_section_patch(section,{("aberrations","active"):True})
    session.save_config("sample")
    session.host_parameters.apply(section,{ZERN_A:0.25,ZERN_B:0.17},source="ImSwitch")
    session.apply_section_patch(section,{ZERN_A:0.33})
    assert {p for o in session.host_parameters.local_overrides(section) for p in o.configuration_values} == {ZERN_B}
    session.host_parameters.restore_protected(section)
    assert session.runtime.get_section_parameter(section,ZERN_A) == 0.33
    assert session.runtime.get_section_parameter(section,ZERN_B) == 0.0


def test_coupled_lattice_write_still_fails_closed(tmp_path):
    session,section,policies=_session(tmp_path)
    catalog=build_host_parameter_catalog(DEFAULT_REGISTRIES)
    policies.set_policy(catalog.get(PERIOD).policy_key,HostParameterPolicy("write"),catalog=catalog)
    session.apply_section_patch(section,{
        ("cgh","active"):True,
        ("cgh","selected_target"):"multi_foci",
        ("cgh","multi_foci","params","n_foci_x"):3,
        ("cgh","multi_foci","params","n_foci_y"):3,
    })
    session.save_config("sample")
    with pytest.raises(NotImplementedError,match="coupled restoration group"):
        session.host_parameters.apply(section,{PERIOD:10.0},source="ImSwitch")
    assert not session.host_parameters.local_overrides(section)
