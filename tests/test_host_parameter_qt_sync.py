"""Qt host writes use the retained binding and unobtrusive override markers."""
from __future__ import annotations

from threading import Thread

import pytest

from slmcore import (
    DEFAULT_REGISTRIES,SLMDefinition,SLMGeometry,SLMIdentity,
    SLMRuntimeFactory,SLMSectionsDefinition,SLMSession,
    SLMConfigurationService,SLMStartupPreferences,SLMWorkspace,
    SectionSplitLayout,
)
from slmcore.application.host_parameters import build_host_parameter_catalog
from slmcore.application.startup_preferences import StartupPreferencesState
from slmcore.setup import HostParameterPolicy

FOCAL = ("patterns","lens_phase","params","focal_mm")


def _qtsession(tmp_path):
    pytest.importorskip("qtpy")
    pytest.importorskip("pyqtgraph")
    try:
        from qtpy import QtWidgets
    except Exception as error:
        pytest.skip(f"Qt binding unavailable: {error}")
    from slmcore.qt import SLMPanel,SLMQtSession

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    definition = SLMDefinition(
        identity=SLMIdentity("slm","host-qt-test"),
        geometry=SLMGeometry(width=32,height=24,pixel_size_um=8),
        sections=SLMSectionsDefinition(layout=SectionSplitLayout(n_sections=1)),
    )
    factory = SLMRuntimeFactory(definition=definition,registries=DEFAULT_REGISTRIES)
    catalog = build_host_parameter_catalog(DEFAULT_REGISTRIES)
    prefs = StartupPreferencesState(SLMStartupPreferences(),lambda _:None)
    from slmcore.workspace import ParameterPolicyStore
    policy_store = ParameterPolicyStore(tmp_path)
    policy_store.set_policy(
        catalog.get(FOCAL).policy_key,
        HostParameterPolicy("write","protected"),catalog=catalog,
    )
    application = SLMSession(
        runtime=factory.create_default(),startup_preferences=prefs,
        parameter_policy_store=policy_store,
        configuration_service=SLMConfigurationService(
            store=SLMWorkspace(tmp_path).config_store(definition.identity,DEFAULT_REGISTRIES),
            runtime_factory=factory,
        ),runtime_factory=factory,
    )
    section = application.runtime.section_keys[0]
    application.apply_section_patch(section,{
        ("patterns","active"):True,
        ("patterns","lens_phase","params","active"):True,
    })
    application.save_config("sample")
    panel = SLMPanel(
        section_snapshots=application.runtime.get_section_snapshots(),
        initial_frame=application.runtime.artifacts.eightbit,
    )
    session = SLMQtSession(application_session=application,panel=panel)
    return app,session,section


def _focal_field(session,section):
    return session.section_collection.section_view(section).groups[
        "patterns"
    ].binding.fields[("lens_phase","params","focal_mm")]


def test_qt_host_write_flushes_editor_then_displays_override_and_restores(tmp_path):
    app,session,section = _qtsession(tmp_path)
    try:
        field = _focal_field(session,section)
        # A draft is still in the debounce bucket; the host must not race it.
        field.set_value(230,emit=True)
        assert session._binding.has_pending_patches
        events = []
        session.sigHostParametersChanged.connect(
            lambda key,event:events.append((key,event.reason,event.changed_paths)),
        )
        capability = session.host_parameters.capability(section,FOCAL)
        assert capability is not None and capability.can_write
        result = session.host_parameters.apply(
            section,{FOCAL:180.0},source="ImSwitch / Intermediate",
            allow_unsaved_changes=True,
        )
        assert not session._binding.has_pending_patches
        assert result.effective[FOCAL] == 180.0
        assert session.runtime.get_section_parameter(section,FOCAL) == 180.0
        assert _focal_field(session,section).value() == 180.0
        assert "●" in _focal_field(session,section).label.text()
        assert "ImSwitch / Intermediate" in _focal_field(session,section).label.toolTip()
        assert "Configuration: 225" in _focal_field(session,section).editor.toolTip()
        assert any(reason == "host_apply" for _,reason,_ in events)

        session.host_parameters.restore_protected(section)
        assert session.runtime.get_section_parameter(section,FOCAL) == 225.0
        assert _focal_field(session,section).value() == 225.0
        assert "●" not in _focal_field(session,section).label.text()
        assert any(reason == "restore" for _,reason,_ in events)
        app.processEvents()
    finally:
        session.dispose()


def test_qt_override_survives_view_rebuild_and_manual_takeover_clears(tmp_path):
    _app,session,section = _qtsession(tmp_path)
    try:
        session.host_parameters.apply(section,{FOCAL:180},source="Intermediate")
        view = session.section_collection.section_view(section)
        view.restore_snapshot(session.runtime.get_section_snapshot(section))
        assert "●" in _focal_field(session,section).label.text()
        field = _focal_field(session,section)
        field.set_value(190,emit=True)
        session.flush_section(section)
        assert not session.host_parameters.overrides(section)
        assert "●" not in _focal_field(session,section).label.text()
        assert session.runtime.get_section_parameter(section,FOCAL) == 190.0
    finally:
        session.dispose()


def test_qt_host_calls_reject_foreign_threads(tmp_path):
    _app,session,section = _qtsession(tmp_path)
    try:
        errors = []
        t = Thread(target=lambda: _read_foreign(session,section,errors))
        t.start()
        t.join()
        assert len(errors) == 1
        assert isinstance(errors[0],RuntimeError)
        assert "Qt thread" in str(errors[0])
    finally:
        session.dispose()


def _read_foreign(session,section,errors):
    try:
        session.host_parameters.catalog(section)
    except Exception as error:
        errors.append(error)


def test_qt_config_load_clears_marker_and_config_source_restores_manual_edit(tmp_path):
    _app,session,section = _qtsession(tmp_path)
    try:
        session.host_parameters.apply(section,{FOCAL:180.0},source="Intermediate")
        session._application_session.load_config(str(session.current_config_path))
        assert session.host_parameters.overrides(section) == ()
        assert "●" not in _focal_field(session,section).label.text()
        _focal_field(session,section).set_value(190,emit=True)
        session.flush_section(section)
        session.host_parameters.restore_config(section,(FOCAL,))
        assert session.runtime.get_section_parameter(section,FOCAL) == 225.0
        assert _focal_field(session,section).value() == 225.0
    finally:
        session.dispose()
