import pytest

from slmcore import DEFAULT_REGISTRIES
from slmcore.application.host_parameters import build_host_parameter_catalog
from slmcore.core.engine.parameters import ParamSpec,param_field
from slmcore.core.engine.registry import SLMRegistries,PatternRegistration
from slmcore.core.engine.section import SectionGeometry,SLMSectionRuntime,SLMSectionState
from slmcore.core.engine.state import StateModel
from dataclasses import dataclass


def test_host_metadata_is_opt_in_and_dataclass_metadata_roundtrips():
    assert ParamSpec(0,int).host_exposable is False
    assert ParamSpec(0,int,host_exposable=True).host_group is None
    with pytest.raises(ValueError,match="host_group"):
        ParamSpec(1,int,host_group="lattice")
    with pytest.raises(ValueError,match="host_group"):
        ParamSpec(1,int,host_exposable=True,host_group="  ")
    with pytest.raises(TypeError,match="host_exposable"):
        ParamSpec(1,int,host_exposable=1)

    @dataclass
    class Example(StateModel):
        value: int = param_field(4,host_exposable=True,host_group="geometry")

    spec = Example().param_specs()["value"]
    assert spec.host_exposable and spec.host_group == "geometry"


def test_catalog_discovers_all_specs_and_groups_lattice_independently_of_access():
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    focal = catalog.get(("patterns","lens_phase","params","focal_mm"))
    assert focal is not None and focal.spec.host_exposable
    assert focal.spec.ptype is float and not focal.available
    assert focal.label == "Focal (mm)"
    geometry = {"period_x_px","period_y_px","fov_x_px","fov_y_px","n_foci_x","n_foci_y"}
    for target in ("multi_foci","multi_foci_vector"):
        entries = [entry for entry in catalog.entries
                   if entry.path[:3] == ("cgh",target,"params")]
        group_members = [entry for entry in entries if entry.spec.host_group == "lattice_geometry"]
        assert {entry.path[-1] for entry in group_members} == geometry
        assert len({entry.policy_key for entry in group_members}) == 1
        assert catalog.get(("cgh",target,"params","square")) is not None
    assert catalog.get(("optics","wavelength_nm")).spec.host_exposable
    assert catalog.get(("optics","pupil_radius_px")).spec.host_exposable
    assert catalog.get(("patterns","linear_phase","params","period_x")).spec.host_exposable
    assert catalog.get(("aberrations","zernike","params","defocus")).spec.host_exposable
    assert catalog.get(("corrections","apply_correction_pattern")).spec.host_exposable
    assert not catalog.get(("patterns","linear_phase","params","active")).spec.host_exposable
    assert len(catalog.policy_groups()) > 30


def test_registry_catalog_survives_section_target_removal():
    registries = DEFAULT_REGISTRIES
    state = SLMSectionState.create(registries)
    state.cgh.remove("multi_foci_vector")
    runtime = SLMSectionRuntime(
        geometry=SectionGeometry(key="sec_0",x=0,y=0,width=64,height=64),
        pixel_size_um=8.0,state=state,registries=registries,
    )
    catalog = build_host_parameter_catalog(registries,runtime=runtime)
    entry = catalog.get(("cgh","multi_foci_vector","params","period_x_px"))
    assert entry is not None and not entry.present and not entry.available
    focal = catalog.get(("patterns","lens_phase","params","focal_mm"))
    assert focal.present and not focal.available  # pattern inactive by default
    assert focal.value == 225.0
    assert catalog.get(("cgh","multi_foci","params","period_y_px")).present


def test_group_permissions_are_scoped_to_target_not_shared_between_targets():
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    a = catalog.get(("cgh","multi_foci","params","period_x_px"))
    b = catalog.get(("cgh","multi_foci_vector","params","period_x_px"))
    assert a.policy_key != b.policy_key
    assert a.spec.host_group == b.spec.host_group
