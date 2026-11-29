"""Host metadata is cached; authorization and section state remain live."""
from __future__ import annotations

import pytest

from slmcore import (
    DEFAULT_REGISTRIES, SLMDefinition, SLMGeometry, SLMIdentity,
    SLMRuntimeFactory, SLMSectionsDefinition, SLMSession, SectionSplitLayout,
)
from slmcore.application.host_parameters import build_host_parameter_catalog
from slmcore.core.engine.registry import PatternRegistration,SLMRegistries
from slmcore.setup import HostParameterPolicy
from slmcore.workspace import ParameterPolicyStore
from test_host_parameter_service import FOCAL,_session


def test_catalog_uses_index_and_preserves_policy_groups():
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    focal = catalog.get(FOCAL)
    assert focal is not None
    assert catalog.get(FOCAL) is focal
    assert catalog.get(("unknown",)) is None
    groups = catalog.policy_groups()
    assert focal in groups[focal.policy_key]
    with pytest.raises(TypeError):
        groups["unexpected"] = ()


def test_cached_schema_does_not_rebuild_for_repeated_queries(tmp_path,monkeypatch):
    from slmcore.application.host_parameters import service as service_module

    session,section,_prefs = _session(tmp_path)
    builds = []
    original = service_module.build_host_parameter_catalog

    def counted(registries,*args,**kwargs):
        builds.append(1)
        return original(registries,*args,**kwargs)

    monkeypatch.setattr(service_module,"build_host_parameter_catalog",counted)
    first = session.host_parameters.capability(section,FOCAL)
    assert first.can_write and first.entry.available
    # The session may already have warmed the schema during its setup.
    assert len(builds) == 0
    definitions = session.host_parameters._schema()

    for _ in range(8):
        assert session.host_parameters.catalog(section)
        assert session.host_parameters.get(section,FOCAL) == 225.0
        assert session.host_parameters.capability(section,FOCAL).can_write
    assert session.host_parameters._schema() is definitions
    assert len(builds) == 0
    session.dispose()


def test_capabilities_reflect_live_section_policy_and_config_load(tmp_path):
    session,section,policies = _session(tmp_path)
    host = session.host_parameters
    initial = host.capability(section,FOCAL)
    assert initial.entry.value is None and initial.can_write
    definitions = host._schema()

    session.save_config("initial")
    session.apply_section_patch(section,{FOCAL:180.0})
    assert host.get(section,FOCAL) == 180.0
    assert host.capability(section,FOCAL).entry.value is None
    assert host._schema() is definitions
    session.load_config(str(session.current_config_path))
    assert host.get(section,FOCAL) == 225.0

    policies.set_policy(initial.entry.policy_key,HostParameterPolicy("read"),catalog=definitions)
    assert host.capability(section,FOCAL).can_read
    assert not host.capability(section,FOCAL).can_write
    with pytest.raises(PermissionError):
        host.apply(section,{FOCAL:185.0},source="Test")
    policies.set_policy(initial.entry.policy_key,None,catalog=definitions)
    assert host.capability(section,FOCAL) is None
    assert host.catalog(section) == ()
    policies.set_policy(initial.entry.policy_key,HostParameterPolicy("read"),catalog=definitions)

    # Only the runtime presence/activity changes. The metadata cache does not.
    session.apply_section_patch(section,{("patterns","lens_phase","params","active"):False})
    assert not host.capability(section,FOCAL).entry.available
    assert host._schema() is definitions
    session.runtime._get_section(section).state.patterns.remove("lens_phase")
    absent = host.capability(section,FOCAL)
    assert absent is not None and not absent.entry.present and not absent.can_read
    assert host.capability(section,("unknown",)) is None
    session.dispose()


def test_plugin_registration_invalidates_session_schema_without_runtime_rebuild(tmp_path):
    registries = SLMRegistries(
        patterns=dict(DEFAULT_REGISTRIES.patterns),
        aberrations=dict(DEFAULT_REGISTRIES.aberrations),
        targets=dict(DEFAULT_REGISTRIES.targets),
        algorithms=dict(DEFAULT_REGISTRIES.algorithms),
    )
    definition = SLMDefinition(
        identity=SLMIdentity("cache-test", "schema"),
        geometry=SLMGeometry(width=32,height=24,pixel_size_um=8),
        sections=SLMSectionsDefinition(layout=SectionSplitLayout(n_sections=1)),
    )
    factory = SLMRuntimeFactory(definition=definition,registries=registries)
    session = SLMSession(runtime=factory.create_default(),runtime_factory=factory,
                         parameter_policy_store=ParameterPolicyStore(tmp_path))
    section = session.runtime.section_keys[0]
    host = session.host_parameters
    initial_schema = host._schema()
    assert host._schema() is initial_schema
    source = registries.patterns["linear_phase"]
    registries.register_pattern(PatternRegistration(
        key="extra_linear",function=source.function,params=source.params,
        metadata=source.metadata,
    ))
    new_schema = host._schema()
    assert new_schema is not initial_schema
    new_path = ("patterns","extra_linear","params","period_x")
    assert new_schema.get(new_path) is not None
    # A newly registered item isn't silently added to an existing section.
    session.parameter_policies.set_policy(
        new_schema.get(new_path).policy_key,
        HostParameterPolicy("read"),catalog=new_schema,
    )
    capability = host.capability(section,new_path)
    assert capability is not None and not capability.entry.present
    session.dispose()


def test_capability_reports_mode_and_never_exposes_values_without_read(tmp_path):
    from slmcore import SLMControlMode
    session,section,policies = _session(tmp_path)
    host = session.host_parameters
    cap = host.capability(section,FOCAL)
    assert cap.can_write and cap.writable_in_editor
    assert cap.entry.value is None
    assert host.capability(section,("optics","wavelength_nm")) is None
    policies.set_policy(cap.entry.policy_key,HostParameterPolicy("read"),
                        catalog=host._schema())
    cap = host.capability(section,FOCAL)
    assert cap.can_read and not cap.can_write
    assert not cap.writable_in_editor
    session.save_config("baseline")
    session.set_control_mode(SLMControlMode.FAST_CONFIG)
    cap = host.capability(section,FOCAL)
    assert cap.permitted_read and not cap.can_read and not cap.can_write
    assert host.get_config(section,FOCAL) == 225.0
    session.dispose()
