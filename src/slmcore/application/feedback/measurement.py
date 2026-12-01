"""Measurement acquisition and source-selection workflow."""

from __future__ import annotations

from typing import Any,Callable,Mapping,Sequence,TYPE_CHECKING

from ...core.measurement import ImageMeasurement
from .component import FeedbackComponent
from .contracts import MeasurementDispatcher,MeasurementRequest

if TYPE_CHECKING:
    from ...core.engine.runtime import SLMRuntime
    from .contracts import SLMFeedbackCallbacks


class MeasurementService(FeedbackComponent):
    """Own the measurement dispatcher and in-flight acquisition requests."""

    def __init__(
        self,
        *,
        runtime_provider: Callable[[], "SLMRuntime"],
        callbacks_provider: Callable[[], "SLMFeedbackCallbacks"],
        editor_writes_allowed: Callable[[], bool],
        feedback_context=None,
        commit_measurement: Callable[...,bool],
        dispatcher: MeasurementDispatcher | None=None,
        measurement_context: Callable[[str],tuple[str | None,float | None]] | None=None,
        validate_measurement_context: Callable[[str],None] | None=None,
    ) -> None:
        super().__init__(
            runtime_provider=runtime_provider,
            callbacks_provider=callbacks_provider,
            editor_writes_allowed=editor_writes_allowed,
            feedback_context=feedback_context,
        )
        self._commit_measurement = commit_measurement
        self._measurement_dispatcher = dispatcher
        self._measurement_context = measurement_context
        self._validate_measurement_context = validate_measurement_context
        self._measurement_requests: dict[str,MeasurementRequest] = {}
        self._request_tokens = {}

    @property
    def dispatcher(self) -> MeasurementDispatcher | None:
        return self._measurement_dispatcher

    def set_dispatcher(self,dispatcher: MeasurementDispatcher | None) -> bool:
        if dispatcher is self._measurement_dispatcher:
            return False
        self._measurement_dispatcher = dispatcher
        return True

    def available_sources(self,section_key: str) -> Sequence[str]:
        measurements = self._measurement_dispatcher
        if measurements is None:
            return ()
        return tuple(measurements.available_sources(section_key))

    def preferred_source(
        self,section_key: str,available: Sequence[str],
    ) -> str | None:
        measurements = self._measurement_dispatcher
        if measurements is None:
            return None
        return measurements.preferred_source(section_key,available)

    def request_measurement(
        self,
        section_key: str,
        source: str,
        *,
        metadata: Mapping[str,Any] | None,
        on_result: Callable[[ImageMeasurement],None],
        on_error: Callable[[Exception],None],
    ) -> None:
        """Dispatch one request, preserving acquisition-time observation context."""
        self._require_editor_mode()
        if self._validate_measurement_context is not None:
            self._validate_measurement_context(section_key)
        context = None if self._feedback_context is None else self._feedback_context.capture()
        fallback = None if self._measurement_context is None else self._measurement_context(section_key)[1]
        runtime = self._runtime
        self.cancel_measurement(section_key)
        token = object()
        self._request_tokens[section_key] = token
        self._callbacks.on_measurement_busy_changed(section_key,True,"Waiting for %s..." % source)

        def finish():
            if self._request_tokens.get(section_key) is not token:
                return False
            self._measurement_requests.pop(section_key,None)
            self._callbacks.on_measurement_busy_changed(section_key,False,"")
            # Busy-state observers can synchronously initiate another request.
            if self._request_tokens.get(section_key) is not token:
                return False
            self._request_tokens.pop(section_key,None)
            return True

        def still_current():
            return (self._editor_writes_allowed() and self._runtime is runtime and
                    (context is None or context.generation == self._feedback_context.observation_planes.selection_generation))

        def report(error):
            if not isinstance(error,Exception):
                error = RuntimeError(str(error))
            self._callbacks.on_measurement_error(section_key,error)
            on_error(error)

        def result_callback(measurement):
            if not finish() or not still_current():
                return
            try:
                if context is not None:
                    measurement = context.normalize(measurement)
                elif fallback is not None and measurement.pixel_size_um is None:
                    from dataclasses import replace
                    measurement = replace(measurement,pixel_size_um=fallback)
            except Exception as error:
                report(error)
                return
            on_result(measurement)

        def error_callback(error):
            if finish() and still_current():
                report(error)

        measurements = self._measurement_dispatcher
        if measurements is None:
            error_callback(RuntimeError("No host measurement provider is configured."))
            return
        payload = dict(metadata or {})
        if context is not None:
            payload.update(context.metadata)
        try:
            request = measurements.acquire(section_key,source,metadata=payload,
                on_result=result_callback,on_error=error_callback)
        except Exception as error:
            error_callback(error)
            return
        if self._request_tokens.get(section_key) is token and request.active:
            self._measurement_requests[section_key] = request

    def cancel_measurement(self,section_key: str) -> None:
        """Cancel a tracked request and report idle, leaving committed measurements intact."""
        token = self._request_tokens.pop(section_key,None)
        request = self._measurement_requests.pop(section_key,None)
        if request is not None:
            request.cancel()
        if token is not None or request is not None:
            self._callbacks.on_measurement_busy_changed(section_key,False,"")

    def acquire(
        self,
        section_key: str,
        source: str,
        *,
        reuse_previous_localization: bool=False,
    ) -> None:
        self._require_editor_mode()

        def commit_result(measurement: ImageMeasurement) -> None:
            try:
                self._commit_measurement(
                    section_key,measurement,
                    reuse_previous_localization=reuse_previous_localization,
                )
            except Exception as error:
                self._callbacks.on_measurement_error(section_key,error)

        self.request_measurement(
            section_key,
            source,
            metadata=self.feedback_measurement_metadata(section_key),
            on_result=commit_result,
            on_error=lambda _error:None,
        )

    def feedback_measurement_metadata(self,section_key: str) -> dict[str,Any]:
        status = self._runtime.get_section_cgh_status(section_key)
        plane_name = None
        if self._measurement_context is not None:
            plane_name,_pixel_size_um = self._measurement_context(section_key)
        return {
            "observation_plane":plane_name,
            "slm_key":self._runtime.identity.key,
            "section_key":section_key,
            "cgh_state":status.result_state.value,
            "cgh_generation":status.result_generation,
            "target_type":status.target_type,
        }

    def cancel_all(self) -> None:
        for section_key in tuple(self._request_tokens):
            self.cancel_measurement(section_key)
