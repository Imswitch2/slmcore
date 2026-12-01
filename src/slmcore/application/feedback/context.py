"""Observation compatibility for active feedback, independent of stored history."""
from __future__ import annotations

from dataclasses import dataclass, replace
from ...core.measurement import ImageMeasurement


@dataclass(frozen=True)
class AcquisitionContext:
    identity: tuple[str, str] | None
    generation: int
    pixel_size_um: float | None

    @classmethod
    def capture(cls, service, *, pixel_size_um=None):
        plane = service.active_plane
        if plane is None and service.list():
            raise RuntimeError("Select an observation plane before acquiring or loading a measurement.")
        if pixel_size_um is None and plane is not None:
            pixel_size_um = service.get(plane).default_pixel_size_um
        return cls(service.active_identity, service.selection_generation, pixel_size_um)

    @property
    def metadata(self):
        return {
            "observation_plane": None if self.identity is None else self.identity[0],
            "observation_plane_created_at": None if self.identity is None else self.identity[1],
        }

    def normalize(self, measurement: ImageMeasurement) -> ImageMeasurement:
        metadata = dict(measurement.metadata)
        changed = False
        for key, value in self.metadata.items():
            if key in metadata and metadata[key] != value:
                raise ValueError("Measurement observation context does not match the requested plane")
            if key not in metadata:
                changed = True
            metadata[key] = value
        scale = measurement.pixel_size_um
        if scale is None:
            scale = self.pixel_size_um
        if not changed and scale == measurement.pixel_size_um:
            return measurement
        return replace(measurement, metadata=metadata, pixel_size_um=scale)


class FeedbackContext:
    def __init__(self, runtime_provider, observation_planes):
        self._runtime_provider = runtime_provider
        self.observation_planes = observation_planes

    def capture(self):
        return AcquisitionContext.capture(self.observation_planes)

    def identity_compatible(self, plane, created_at):
        active = self.observation_planes.active_identity
        if active is None:
            return not self.observation_planes.list() and plane is None and created_at is None
        return (plane, created_at) == active

    def is_compatible(self, acquisition):
        return acquisition is not None and self.identity_compatible(
            acquisition.metadata.get("observation_plane"),
            acquisition.metadata.get("observation_plane_created_at"),
        )

    def current_measurement(self, section):
        return self.feedback_inspection(section).measurement

    def require_current_measurement(self, section):
        measurement = self.current_measurement(section)
        if measurement is None:
            raise RuntimeError("No measurement compatible with the active observation plane")
        return measurement

    def feedback_inspection(self, section):
        raw = self._runtime_provider().get_section_feedback_inspection(section)
        if raw.measurement is not None and not self.is_compatible(raw.measurement.acquisition):
            return replace(raw, measurement=None, current_evaluation=None)
        return raw

    def feedback_status(self, section):
        raw = self._runtime_provider().get_section_feedback_status(section)
        reuse = getattr(raw, "previous_localization_context", None)
        previous = raw.previous_localization_available and (
            self.identity_compatible(*reuse[:2]) if reuse is not None
            else not self.observation_planes.list()
        )
        if raw.acquisition_available and self.current_measurement(section) is None:
            return replace(raw, acquisition_available=False, localization_available=False,
                measurement_metrics={}, previous_localization_available=previous,
                localization_matched_count=0, localization_inferred_count=0,
                localization_total_count=0, localization_missing_count=0,
                localization_unmatched_detection_count=0, localization_rms_residual_px=None,
                localization_reused_previous=False)
        if previous != raw.previous_localization_available:
            return replace(raw, previous_localization_available=previous)
        return raw
