"""07ter-B: concise, stable policy UI without exposing CGH internals."""
import pytest

from slmcore import DEFAULT_REGISTRIES
from slmcore.application.host_parameters import (
    build_host_parameter_catalog,HostParameterPolicyResolver,
)
from slmcore.core.engine.parameters import ParamSpec
from slmcore.setup import HostControlPreferences,HostParameterPolicy


def _entry(catalog,*path):
    item=catalog.get(tuple(path))
    assert item is not None
    return item


def test_regular_patterns_remain_present_and_eligible():
    catalog=build_host_parameter_catalog(DEFAULT_REGISTRIES)
    groups=catalog.policy_groups()
    for name in DEFAULT_REGISTRIES.patterns:
        params=[entry for entry in catalog.entries
                if entry.path[:2] == ("patterns",name) and entry.path[-1] != "active"]
        assert params
        assert all(entry.spec.host_exposable and entry.spec.policy_visible for entry in params)
        assert all(entry.policy_key in groups for entry in params)


def test_only_meaningful_multifoci_parameters_visible():
    catalog=build_host_parameter_catalog(DEFAULT_REGISTRIES)
    groups=catalog.policy_groups()
    expected={
        "multi_foci":{"square","period_x_px","period_y_px","n_foci_x","n_foci_y",
                      "fov_x_px","fov_y_px","stagger"},
        "multi_foci_vector":{"square","period_x_px","period_y_px","n_foci_x",
                             "n_foci_y","fov_x_px","fov_y_px","stagger",
                             "stagger_axis","rotation_deg","skew_deg"},
    }
    for target,names in expected.items():
        shown={entry.path[-1] for members in groups.values() for entry in members
               if entry.path[:2] == ("cgh",target)}
        assert shown == names
        for name in ("square","stagger"):
            assert _entry(catalog,"cgh",target,"params",name).spec.host_exposable
        if target == "multi_foci_vector":
            assert _entry(catalog,"cgh",target,"params","stagger_axis").spec.host_exposable
    # The catalog still knows these specs for normal computing/config review.
    for name in ("resolution_priority","min_foci_delta","max_foci_delta"):
        entry=_entry(catalog,"cgh","multi_foci","params",name)
        assert not entry.spec.policy_visible
        assert entry.policy_key not in groups


def test_zernike_one_policy_group_all_coefficients():
    catalog=build_host_parameter_catalog(DEFAULT_REGISTRIES)
    entries=[x for x in catalog.entries if x.path[:2] == ("aberrations","zernike")]
    assert len(entries) == 10
    assert len({entry.policy_key for entry in entries}) == 1
    key=entries[0].policy_key
    assert len(catalog.policy_groups()[key]) == 10
    prefs=HostControlPreferences(policies={key:HostParameterPolicy("read","protected")})
    resolver=HostParameterPolicyResolver(catalog,prefs)
    for entry in entries:
        assert entry.spec.host_exposable
        assert resolver.effective("any",entry.path).category.value == "protected"
    # Coupled group writes are intentionally disabled until 07ter-C separates
    # policy grouping from restoration grouping.


def test_hidden_parameters_cannot_gain_access_or_protection_by_saved_key():
    catalog=build_host_parameter_catalog(DEFAULT_REGISTRIES)
    entry=_entry(catalog,"cgh","multi_foci","params","resolution_priority")
    active=_entry(catalog,"patterns","lens_phase","params","active")
    prefs=HostControlPreferences(policies={
        entry.policy_key:HostParameterPolicy("write","protected"),
        active.policy_key:HostParameterPolicy("write","protected"),
    })
    resolver=HostParameterPolicyResolver(catalog,prefs)
    for item in (entry,active):
        assert resolver.effective("any",item.path) == HostParameterPolicy()
        assert not resolver.may_read("any",item.path)
        assert item.policy_key not in catalog.policy_groups()


def test_param_spec_validates_visibility_flag():
    with pytest.raises(TypeError,match="policy_visible"):
        ParamSpec(0,int,policy_visible="false")
