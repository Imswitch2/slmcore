"""Shared optical context must not mutate or duplicate section feedback."""
import numpy as np
import pytest

from slmcore import ImageMeasurement, SLMSession, SLMSessionCallbacks
from slmcore.application.observation import ObservationPlaneService
from slmcore.workspace import ObservationPlaneDefinition, ObservationPlaneStore
from test_application_feedback import _runtime, _Dispatcher, _Request, _attach_reference_localization


def _setup(tmp_path):
    store = ObservationPlaneStore(tmp_path)
    store.add(ObservationPlaneDefinition(name='P1', default_pixel_size_um=.1, preferred_detector='cam'))
    store.add(ObservationPlaneDefinition(name='P2', default_pixel_size_um=.2, preferred_detector='cam2'))
    service = ObservationPlaneService(store)
    assert service.active_plane is None
    service.select('P1')
    return service


def _image(**kwargs):
    return ImageMeasurement(image=np.zeros((96,112)), source='cam', **kwargs)


def test_shared_selection_hides_and_restores_without_runtime_mutation(tmp_path, monkeypatch):
    service = _setup(tmp_path)
    changes, refreshes = [], []
    service.subscribe_selection_changed(changes.append)
    a = SLMSession(runtime=_runtime(), observation_plane_service=service,
                   callbacks=SLMSessionCallbacks(on_feedback_state_changed=refreshes.append,
                                                 on_section_refresh_requested=refreshes.append))
    b = SLMSession(runtime=_runtime(serial='B'), observation_plane_service=service)
    key = 'sec_0'
    _attach_reference_localization(a)
    _attach_reference_localization(b)
    original_a = a.feedback.current_measurement(key)
    original_b = b.feedback.current_measurement(key)
    raw_status = b.runtime.get_section_cgh_status(key)
    def forbidden(*args, **kwargs):
        pytest.fail('A plane change must not mutate the runtime')
    for session in (a,b):
        for name in ('clear_section_feedback_measurement','prepare_section_base_cgh','set_section_feedback_measurement'):
            monkeypatch.setattr(session.runtime,name,forbidden)
    assert a.feedback.select_observation_plane(key,'P2')
    assert b.feedback.active_observation_plane(key) == 'P2'
    for session, original in ((a,original_a),(b,original_b)):
        assert session.feedback.current_measurement(key) is None
        assert session.runtime.get_section_feedback_inspection(key).measurement is original
        status = session.feedback.feedback_status(key)
        assert not status.acquisition_available
        assert not status.localization_available
        assert not status.previous_localization_available
    with pytest.raises(RuntimeError, match='compatible'):
        b.feedback.apply_intensity_feedback(key,raise_errors=True)
    with pytest.raises(RuntimeError, match='compatible'):
        b.feedback.localization_candidate(key,{})
    assert b.feedback.select_observation_plane(key,'P1')
    assert not service.select('P1')
    assert a.feedback.current_measurement(key) is original_a
    assert b.feedback.current_measurement(key) is original_b
    assert b.feedback.feedback_status(key).localization_available
    assert b.runtime.get_section_cgh_status(key) == raw_status
    assert changes == ['P2','P1']
    assert refreshes == []
    a.dispose(); b.dispose(); service.dispose()


def test_new_measurement_replaces_only_its_section_and_reuse_context(tmp_path):
    service = _setup(tmp_path)
    a = SLMSession(runtime=_runtime(), observation_plane_service=service)
    b = SLMSession(runtime=_runtime(serial='B'), observation_plane_service=service)
    key = 'sec_0'
    _attach_reference_localization(a)
    _attach_reference_localization(b)
    original_a = a.feedback.current_measurement(key)
    original_b = b.feedback.current_measurement(key)
    service.select('P2')
    image = _image(detector='cam')
    assert a.feedback.commit_measurement(key,image,reuse_previous_localization=True) is False
    current = a.feedback.current_measurement(key)
    assert current.acquisition.measurement_id == image.measurement_id
    assert current.acquisition.observation_plane == 'P2'
    assert current.acquisition.pixel_size_um == .2
    assert current.localization is None
    service.select('P1')
    assert a.feedback.current_measurement(key) is None
    assert a.runtime.get_section_feedback_inspection(key).measurement is not original_a
    assert not a.feedback.feedback_status(key).previous_localization_available
    assert b.feedback.current_measurement(key) is original_b
    a.dispose(); b.dispose(); service.dispose()


def test_definition_identity_and_catalog_lifecycle(tmp_path):
    store = ObservationPlaneStore(tmp_path)
    service = ObservationPlaneService(store)
    events=[]
    service.subscribe_selection_changed(events.append)
    original = store.add(ObservationPlaneDefinition(name='P1'))
    assert service.active_identity == ('P1',original.created_at)
    generation = service.selection_generation
    store.add(ObservationPlaneDefinition(name='P2'))
    store.update('P1',description='changed',preferred_detector='cam')
    assert service.selection_generation == generation
    assert service.select('P1') is False
    with pytest.raises(KeyError): service.select('invalid')
    session = SLMSession(runtime=_runtime(), observation_plane_service=service)
    session.feedback.commit_measurement('sec_0',_image())
    store.delete('P1')
    assert service.active_plane is None
    new = store.add(original)
    assert new.created_at != original.created_at
    service.select('P1')
    assert session.feedback.current_measurement('sec_0') is None
    assert events == ['P1',None,'P1']
    store.reload()
    assert service.active_identity == ('P1',new.created_at)
    session.dispose(); service.dispose()


def test_no_catalog_legacy_and_conflicting_provenance(tmp_path):
    session = SLMSession(runtime=_runtime())
    image = _image()
    session.runtime.set_section_feedback_measurement('sec_0',image)
    assert session.feedback.current_measurement('sec_0') is not None
    session.dispose()
    service = _setup(tmp_path)
    session = SLMSession(runtime=_runtime(), observation_plane_service=service)
    legacy = _image(metadata={'observation_plane':'P1'})
    session.runtime.set_section_feedback_measurement('sec_0',legacy)
    assert session.feedback.current_measurement('sec_0') is None
    session.feedback.commit_measurement('sec_0',image)
    current = session.feedback.current_measurement('sec_0')
    with pytest.raises(ValueError,match='context'):
        session.feedback.commit_measurement('sec_0',_image(metadata={'observation_plane':'P2'}))
    assert session.feedback.current_measurement('sec_0') is current
    session.dispose(); service.dispose()


def test_operation_guard_and_detector_override(tmp_path):
    service = _setup(tmp_path)
    a = SLMSession(runtime=_runtime(), observation_plane_service=service)
    b = SLMSession(runtime=_runtime(serial='B'), observation_plane_service=service)
    available=('cam','cam2','override')
    a.feedback.set_source_override('sec_0','override')
    assert a.feedback.preferred_source('sec_0',available) == 'override'
    owner=object()
    service.set_operation_active(owner,True)
    assert not b.feedback.select_observation_plane('sec_0','P1')
    with pytest.raises(RuntimeError,match='automatic feedback'):
        b.feedback.select_observation_plane('sec_0','P2')
    with pytest.raises(RuntimeError,match='automatic feedback'):
        service.store.delete('P1')
    assert service.active_plane == 'P1'
    service.set_operation_active(owner,False)
    service.select('P2')
    assert a.feedback.preferred_source('sec_0',available) == 'cam2'
    service.select('P1')
    assert a.feedback.preferred_source('sec_0',available) == 'cam'
    a.dispose(); b.dispose(); service.dispose()


@pytest.mark.parametrize('return_to_p1',[False,True])
def test_obsolete_acquisition_cannot_replace_existing_measurement(tmp_path,return_to_p1):
    service = _setup(tmp_path)
    dispatcher = _Dispatcher()
    busy=[]
    session=SLMSession(runtime=_runtime(),observation_plane_service=service,
        measurement_dispatcher=dispatcher,callbacks=SLMSessionCallbacks(
            on_feedback_measurement_busy_changed=lambda key,value,message:busy.append(value)))
    session.feedback.commit_measurement('sec_0',_image())
    original=session.feedback.current_measurement('sec_0')
    session.feedback.acquire('sec_0','cam')
    service.select('P2')
    if return_to_p1: service.select('P1')
    dispatcher.complete(_image())
    assert session.runtime.get_section_feedback_inspection('sec_0').measurement is original
    assert busy == [True,False]
    session.dispose(); service.dispose()


def test_superseded_cancelled_and_runtime_change_callbacks(tmp_path):
    service=_setup(tmp_path)
    dispatcher=_Dispatcher()
    busy=[]
    session=SLMSession(runtime=_runtime(),observation_plane_service=service,
        measurement_dispatcher=dispatcher,callbacks=SLMSessionCallbacks(
            on_feedback_measurement_busy_changed=lambda key,value,message:busy.append(value)))
    session.feedback.acquire('sec_0','cam')
    session.feedback.acquire('sec_0','cam')
    assert dispatcher.pending[0][0].cancelled
    dispatcher.complete(_image(),index=0)
    assert busy[-1] is True
    image=_image()
    dispatcher.complete(image,index=1)
    assert session.feedback.current_measurement('sec_0').acquisition.measurement_id == image.measurement_id
    assert busy[-1] is False
    session.feedback.acquire('sec_0','cam')
    session.feedback.prepare_runtime_change()
    assert dispatcher.pending[-1][0].cancelled
    dispatcher.complete(_image())
    dispatcher.pending[-1][2](RuntimeError('late error'))
    assert session.feedback.current_measurement('sec_0').acquisition.measurement_id == image.measurement_id
    assert busy[-1] is False
    session.dispose(); service.dispose()


def test_synchronous_completion_and_provenance_roundtrip(tmp_path):
    from slmcore.core.config.model import _acquisition_to_dict,_acquisition_from_dict
    service=_setup(tmp_path)
    class Sync(_Dispatcher):
        def acquire(self,section_key,source,*,metadata,on_result,on_error):
            request=_Request()
            on_result(_image(pixel_size_um=.125))
            request._active=False
            return request
    busy=[]
    session=SLMSession(runtime=_runtime(),observation_plane_service=service,
        measurement_dispatcher=Sync(),callbacks=SLMSessionCallbacks(
            on_feedback_measurement_busy_changed=lambda key,value,message:busy.append(value)))
    session.feedback.acquire('sec_0','cam')
    acquired=session.feedback.current_measurement('sec_0').acquisition
    assert acquired.pixel_size_um == .125
    assert acquired.metadata['observation_plane_created_at'] == service.active_identity[1]
    restored=_acquisition_from_dict(_acquisition_to_dict(acquired))
    assert restored.pixel_size_um == .125
    assert session.feedback.context.is_compatible(restored)
    assert busy == [True,False]
    session.dispose(); service.dispose()


def test_noop_preserves_request_but_scale_edit_rejects_late_result(tmp_path):
    service=_setup(tmp_path)
    dispatcher=_Dispatcher()
    session=SLMSession(runtime=_runtime(),observation_plane_service=service,measurement_dispatcher=dispatcher)
    session.feedback.acquire('sec_0','cam')
    assert not service.select('P1')
    dispatcher.complete(_image())
    original=session.feedback.current_measurement('sec_0')
    assert original.acquisition.pixel_size_um == .1
    session.feedback.acquire('sec_0','cam')
    service.update('P1',default_pixel_size_um=.3)
    dispatcher.complete(_image())
    assert session.feedback.current_measurement('sec_0') is original
    session.dispose(); service.dispose()


def test_automatic_workflow_guard_is_released_on_stop(tmp_path):
    from slmcore.host import SLMDeviceProvider,SLMHostServices
    service=_setup(tmp_path)
    dispatcher=_Dispatcher()
    a=SLMSession(runtime=_runtime(),observation_plane_service=service,measurement_dispatcher=dispatcher,
        host_services=SLMHostServices(device=SLMDeviceProvider(upload_frame=lambda frame:None)))
    b=SLMSession(runtime=_runtime(serial='B'),observation_plane_service=service)
    assert a.feedback.start_automatic_feedback('sec_0',rounds=1,source='cam')
    with pytest.raises(RuntimeError,match='automatic feedback'):
        b.feedback.select_observation_plane('sec_0','P2')
    a.feedback.stop_automatic_feedback()
    assert b.feedback.select_observation_plane('sec_0','P2')
    a.dispose(); b.dispose(); service.dispose()


def test_saved_measurement_and_localization_survive_hdf5_roundtrip(tmp_path):
    from slmcore import DEFAULT_REGISTRIES, SLMRuntime
    from slmcore.workspace import SLMConfigStore
    service=_setup(tmp_path/'planes')
    session=SLMSession(runtime=_runtime(),observation_plane_service=service)
    _attach_reference_localization(session,pixel_size_um=.125)
    original=session.feedback.current_measurement('sec_0')
    configs=SLMConfigStore(tmp_path/'configs',DEFAULT_REGISTRIES)
    path=configs.save('feedback.h5',session.runtime.create_config(),'feedback',overwrite=False).path
    config,warnings=configs.load(path)
    restored=SLMRuntime.from_config(config,registries=DEFAULT_REGISTRIES)
    other=SLMSession(runtime=restored,observation_plane_service=service)
    current=other.feedback.current_measurement('sec_0')
    assert current.acquisition.measurement_id == original.acquisition.measurement_id
    assert current.acquisition.pixel_size_um == .125
    assert current.localization is not None
    assert other.feedback.feedback_status('sec_0').previous_localization_available
    service.select('P2')
    assert other.feedback.current_measurement('sec_0') is None
    service.select('P1')
    assert other.feedback.current_measurement('sec_0') is current
    session.dispose(); other.dispose(); service.dispose()
