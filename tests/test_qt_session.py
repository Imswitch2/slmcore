import numpy as np
import pytest

from slmcore import DEFAULT_REGISTRIES,SLMGeometry,SLMIdentity,SLMRuntime
from slmcore.core.cgh import CGHResult
from slmcore.host import SLMDeviceProvider,SLMHostServices
from slmcore.core.engine.section import split_slm_geometry


def _app():
    pytest.importorskip("qtpy")
    pytest.importorskip("pyqtgraph")
    try:
        from qtpy import QtWidgets
    except Exception as error:
        pytest.skip(f"Qt bindings are unavailable: {error}")

    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication([])
    return app


def _runtime() -> SLMRuntime:
    geometry = SLMGeometry(width=32,height=32,pixel_size_um=1.0)
    runtime = SLMRuntime(
        identity=SLMIdentity("slm","SER123"),
        geometry=geometry,
        section_geometries=split_slm_geometry(geometry,1),
        registries=DEFAULT_REGISTRIES,
    )
    runtime.apply_section_patch(
        "sec_0",
        {
            ("cgh","active"):True,
            ("cgh","selected_target"):"multi_foci",
        },
    )
    return runtime


class _Handle:
    def __init__(self):
        self.cancelled = False

    def cancel(self):
        self.cancelled = True


class _Executor:
    def __init__(self):
        self.submissions = []
        self.disposed = False

    def submit(self,job,on_result,on_error):
        handle = _Handle()
        self.submissions.append((job,on_result,on_error,handle))
        return handle

    def complete(self,index=-1):
        job,on_result,_on_error,_handle = self.submissions[index]
        pattern = np.full(
            job.spec.context.shape,
            1j,
            dtype=np.complex128,
        )
        on_result(CGHResult(
            generation=job.generation,
            spec=job.spec,
            target_name=job.target_name,
            pattern=pattern,
        ))

    def dispose(self):
        self.disposed = True


def _session(*,auto_upload_frame=True,executor=None,observation_plane_store=None):
    _app()
    from slmcore import SLMSession
    from slmcore.qt import SLMPanel,SLMQtSession

    runtime = _runtime()
    panel = SLMPanel(
        section_snapshots=runtime.get_section_snapshots(),
        initial_frame=runtime.artifacts.eightbit,
    )
    uploads = []
    application = SLMSession(
        runtime=runtime,
        host_services=SLMHostServices(
            device=SLMDeviceProvider(
                upload_frame=lambda frame: uploads.append(
                    np.array(frame,copy=True)
                ),
            ),
        ),
        cgh_executor=executor,
        auto_upload_frame=auto_upload_frame,
        observation_plane_store=observation_plane_store,
    )
    session = SLMQtSession(
        application_session=application,panel=panel,
    )
    return runtime,panel.section_collection,session,uploads


def test_cgh_action_dispatch_preserves_qt_behavior_over_application_session():
    app = _app()
    executor = _Executor()
    runtime,collection,session,uploads = _session(executor=executor)
    computing = []
    session.sigCghComputingChanged.connect(
        lambda section_key,value:computing.append((section_key,value))
    )

    try:
        collection.sigCghActionRequested.emit("sec_0","compute",{})
        app.processEvents()

        assert len(executor.submissions) == 1
        assert session.is_cgh_computing("sec_0")
        assert computing[-1] == ("sec_0",True)

        executor.complete()
        app.processEvents()

        result = runtime.get_section_cgh_result_copy("sec_0")
        assert result is not None
        assert not session.is_cgh_computing("sec_0")
        assert computing[-1] == ("sec_0",False)
        assert len(uploads) == 1
    finally:
        session.dispose()
        collection.deleteLater()


def test_cancelled_cgh_result_is_inert_even_if_executor_calls_back_late():
    app = _app()
    executor = _Executor()
    runtime,collection,session,_uploads = _session(executor=executor)

    try:
        session.compute_base_cgh("sec_0",confirm_feedback_loss=False)
        assert len(executor.submissions) == 1
        handle = executor.submissions[0][3]

        assert session.cancel_cgh("sec_0")
        assert handle.cancelled
        assert not session.is_cgh_computing("sec_0")

        executor.complete(0)
        app.processEvents()
        assert runtime.get_section_cgh_result_copy("sec_0") is None
    finally:
        session.dispose()
        collection.deleteLater()


def test_injected_executor_is_not_owned_by_qt_session():
    executor = _Executor()
    _runtime_value,collection,session,_uploads = _session(
        executor=executor,
    )
    session.dispose()
    collection.deleteLater()

    assert not executor.disposed


def test_auto_upload_policy_keeps_preview_publication_independent():
    _app()
    runtime,collection,session,uploads = _session(
        auto_upload_frame=False,
        executor=_Executor(),
    )
    frames = []
    session.sigFrameChanged.connect(
        lambda frame:frames.append(np.array(frame,copy=True))
    )

    try:
        session.publish_current_frame()
        assert len(frames) == 1
        assert uploads == []

        session.upload_current_frame()
        assert len(uploads) == 1
        np.testing.assert_array_equal(uploads[0],runtime.artifacts.eightbit)
    finally:
        session.dispose()
        collection.deleteLater()


def test_defer_frame_upload_coalesces_physical_upload_only():
    _app()
    _runtime_value,collection,session,uploads = _session(
        auto_upload_frame=True,
        executor=_Executor(),
    )
    frames = []
    session.sigFrameChanged.connect(lambda frame:frames.append(frame))

    try:
        with session.defer_frame_upload():
            session.publish_current_frame()
            session.publish_current_frame()

        assert len(frames) == 2
        assert len(uploads) == 1
    finally:
        session.dispose()
        collection.deleteLater()


def test_panel_session_owns_standard_view_and_device_wiring():
    app = _app()
    from slmcore import SLMSession
    from slmcore.qt import SLMPanel,SLMQtSession

    runtime = _runtime()
    panel = SLMPanel(
        section_snapshots=runtime.get_section_snapshots(),
        initial_frame=np.zeros_like(runtime.artifacts.eightbit),
    )
    events = []
    uploads = []
    device = SLMDeviceProvider(
        upload_frame=lambda frame:uploads.append(np.array(frame,copy=True)),
        connect=lambda:(events.append("connect") or (True,"SER123")),
        disconnect=lambda:(events.append("disconnect") or (True,"closed")),
        requires_explicit_connection=True,
    )
    application = SLMSession(
        runtime=runtime,
        host_services=SLMHostServices(device=device),
        cgh_executor=_Executor(),
    )
    session = SLMQtSession(
        application_session=application,panel=panel,
    )

    try:
        assert panel.connection_control_visible
        panel._connection_button.setChecked(True)
        app.processEvents()
        assert events == ["connect"]
        assert panel.connection_state
        assert len(uploads) == 1

        session.publish_current_frame()
        app.processEvents()
        np.testing.assert_array_equal(
            panel.preview_view.current_frame,runtime.artifacts.eightbit,
        )

        panel._connection_button.setChecked(False)
        app.processEvents()
        assert events == ["connect","disconnect"]
        assert not panel.connection_state
    finally:
        session.dispose()
        panel.deleteLater()


def test_feedback_window_reuses_one_cgh_session_inspection_per_refresh():
    app=_app()
    runtime,_collection,session,_uploads=_session()
    original=runtime.get_section_cgh_session_inspection
    calls=[]
    def counted(section_key):
        calls.append(section_key)
        return original(section_key)
    runtime.get_section_cgh_session_inspection=counted
    try:
        session._feedback.open_window("sec_0")
        app.processEvents()
        assert calls == ["sec_0"]

        calls.clear()
        session._feedback.synchronize_section("sec_0")
        app.processEvents()
        assert calls == ["sec_0"]

        calls.clear()
        session.synchronize_feedback_state("sec_0")
        app.processEvents()
        assert calls == []

        calls.clear()
        session.feedback_service.set_source_override("sec_0","other_cam")
        app.processEvents()
        assert calls == []
    finally:
        runtime.get_section_cgh_session_inspection=original
        session.dispose()


def test_cgh_window_reopened_after_config_prepare_survives_delayed_destroy(tmp_path):
    """Late destroyed signals from old windows must not unregister new ones."""
    app = _app()
    from qtpy import QtCore
    from slmcore.workspace import ObservationPlaneDefinition,ObservationPlaneStore

    runtime,collection,session,_uploads = _session()
    planes = ObservationPlaneStore(tmp_path)
    planes.add(ObservationPlaneDefinition(name="Sample"))
    planes.add(ObservationPlaneDefinition(name="Intermediate"))
    session._application_session.observation_planes.store = planes

    try:
        session.open_measurements("sec_0")
        old = session._feedback.window("sec_0")
        assert old is not None
        # In-place config loads close modeless CGH sessions, then the user can
        # reopen one before Qt's old DeferredDelete event is dispatched.
        session.prepare_runtime_state_change()
        session.open_measurements("sec_0")
        current = session._feedback.window("sec_0")
        assert current is not None and current is not old
        QtCore.QCoreApplication.sendPostedEvents(
            None,QtCore.QEvent.DeferredDelete,
        )
        app.processEvents()
        assert session._feedback.window("sec_0") is current

        selector = current.observation_plane_combo
        index = selector.findData("Intermediate")
        assert index >= 0
        selector.setCurrentIndex(index)
        assert session.feedback_service.active_observation_plane("sec_0") == "Intermediate"
        assert session._feedback.window("sec_0") is current
        assert selector.currentData() == "Intermediate"
        # A subsequent backend refresh still reaches the reopened window.
        session.feedback_service.select_observation_plane("sec_0","Sample")
        assert selector.currentData() == "Sample"
    finally:
        session.dispose()
        collection.deleteLater()


def test_public_measurement_observation_api_tracks_manual_and_host_selection(tmp_path):
    from slmcore.workspace.observation_plane_store import (
        ObservationPlaneDefinition,ObservationPlaneStore,
    )

    _app()
    store = ObservationPlaneStore(tmp_path)
    store.add(ObservationPlaneDefinition(name="Intermediate"))
    store.add(ObservationPlaneDefinition(name="Sample"))
    runtime,collection,session,_uploads = _session(observation_plane_store=store)
    selection_events = []
    session.sigMeasurementObservationPlaneChanged.connect(
        selection_events.append
    )
    before = np.array(runtime.artifacts.eightbit,copy=True)

    try:
        assert session.list_measurement_observation_planes() == (
            "Intermediate","Sample",
        )
        assert session.get_measurement_observation_plane("sec_0") is None
        assert session.select_measurement_observation_plane("sec_0","Intermediate")
        assert session.get_measurement_observation_plane("sec_0") == "Intermediate"
        assert selection_events == ["Intermediate"]

        # Selecting the same plane and unrelated feedback refreshes are silent.
        assert not session.select_measurement_observation_plane("sec_0","Intermediate")
        session._on_feedback_state_changed("sec_0")
        assert len(selection_events) == 1

        # CGH window selection uses the same underlying feedback service.
        assert session.feedback_service.select_observation_plane("sec_0","Sample")
        assert selection_events[-1] == "Sample"
        assert session.get_measurement_observation_plane("sec_0") == "Sample"

        with pytest.raises(KeyError):
            session.select_measurement_observation_plane("missing","Sample")
        with pytest.raises(KeyError):
            session.select_measurement_observation_plane("sec_0","Unknown")
        assert selection_events[-1] == "Sample"

        np.testing.assert_array_equal(runtime.artifacts.eightbit,before)
    finally:
        session.dispose()
        collection.deleteLater()


def test_public_measurement_observation_api_allows_fast_config(tmp_path):
    from slmcore.workspace.observation_plane_store import (
        ObservationPlaneDefinition,ObservationPlaneStore,
    )
    from slmcore.application.control_mode import SLMControlMode

    _app()
    store=ObservationPlaneStore(tmp_path)
    store.add(ObservationPlaneDefinition(name="Intermediate"))
    store.add(ObservationPlaneDefinition(name="Sample"))
    _runtime_value,collection,session,_uploads = _session(observation_plane_store=store)
    try:
        session._application_session._control_mode = SLMControlMode.FAST_CONFIG
        before = _runtime_value.artifacts.eightbit.copy()
        assert session.select_measurement_observation_plane("sec_0","Intermediate")
        assert not session.select_measurement_observation_plane("sec_0","Intermediate")
        assert session.select_measurement_observation_plane("sec_0","Sample")
        np.testing.assert_array_equal(_runtime_value.artifacts.eightbit,before)
    finally:
        session._application_session._control_mode = SLMControlMode.EDITOR
        session.dispose()
        collection.deleteLater()


def test_configuration_load_commit_emits_public_outcome():
    from slmcore.application.configuration import ConfigLoadOutcome

    _app()
    _runtime_value,collection,session,_uploads = _session()
    committed = []
    session.sigConfigurationLoaded.connect(committed.append)
    try:
        # The event uses the committed outcome, including partial failures,
        # not a guessed "success" boolean or a frame-upload notification.
        outcome = ConfigLoadOutcome(
            path="/tmp/config.h5",metadata=object(),report=None,
            runtime_replaced=False,failed_section_snapshots={"sec_0":object()},
        )
        session._on_application_config_committed(outcome)
        assert committed == [outcome]
        assert "sec_0" in committed[0].failed_section_snapshots
        # Ordinary feedback updates are not configuration-load notifications.
        session._on_feedback_state_changed("sec_0")
        assert committed == [outcome]
    finally:
        session.dispose()
        collection.deleteLater()


def test_panel_remains_disconnected_in_fallback_and_after_upload_failure():
    app = _app()
    from slmcore import SLMSession
    from slmcore.qt import SLMPanel,SLMQtSession

    runtime = _runtime()
    panel = SLMPanel(
        section_snapshots=runtime.get_section_snapshots(),
        initial_frame=np.zeros_like(runtime.artifacts.eightbit),
    )
    available = False
    hardware_present = False
    fail_upload = False
    uploads = []

    def connect():
        nonlocal available
        available = hardware_present
        return available,"SER123" if available else "Mock fallback"

    def upload(frame):
        nonlocal available
        uploads.append(frame)
        if fail_upload:
            available = False
            raise RuntimeError("USB connection lost")

    application = SLMSession(
        runtime=runtime,host_services=SLMHostServices(device=SLMDeviceProvider(
            upload_frame=upload,connect=connect,disconnect=lambda:True,
            requires_explicit_connection=True,can_upload_frame=lambda:available,
        )),cgh_executor=_Executor(),
    )
    session = SLMQtSession(application_session=application,panel=panel)
    session.sigError.disconnect(panel.show_error)
    try:
        assert not session.initialize_device().connected
        assert not panel.connection_state
        session.publish_current_frame()
        assert not uploads
        hardware_present = True
        assert session.connect_device().connected
        assert panel.connection_state and len(uploads) == 1
        fail_upload = True
        session.publish_current_frame()
        app.processEvents()
        assert not panel.connection_state
        session.publish_current_frame()
        assert len(uploads) == 2
    finally:
        session.dispose()
        panel.deleteLater()
