# SLMCore public host API (0.2)

This document defines the supported integration surface for embedding SLMCore in
another application. Use the same interfaces with the released package and an
editable development checkout. Existing imports are retained; this document is
not a promise that every internal service or widget is a stable host API.

## Entry points

| Import | Responsibility |
| --- | --- |
| `slmcore` | Setup definitions and validation, workspace, runtime and toolkit-neutral application session (`SLMRuntimeFactory`, `SLMSession`, `SLMSessionCallbacks`, `SLMConfigurationService`), physical `SLMSectionAddress`, configuration and control-mode types. |
| `slmcore.host` | `SLMHostServices`, `SLMDeviceProvider`, `MockSLMDeviceProvider`, `DeviceConnectionResult`, `MeasurementProvider`, `MeasurementRequestHandle`, `create_image_measurement` and the public host-parameter types. |
| `slmcore.qt` | `SLMQtSessionFactory`, `SLMQtSession`, `SLMQtSessionGroup`, `SLMWorkspaceCoordinator` and the reusable panels and layout policies. |
| `session.host_parameters` | Permission-aware discovery, reads, writes and restoration. Available on both the application and Qt sessions. |

The base package does not import Qt. Use the optional `qt` extra to embed the
Qt interface. See the [README](README.md) for a complete minimal Qt composition
and [ARCHITECTURE.md](ARCHITECTURE.md) for internal responsibilities.

The host supplies the workspace location, setup definitions, device and detector
adapters, and any host-owned persistence callback. Construct Qt sessions through
`SLMQtSessionFactory.create(...)`, which returns `(session, panel)`. For a
headless host, compose the runtime and application session with the public
runtime/configuration factories and callbacks.

## Physical addressing and shared observation plane

Reuse a single Qt session factory and workspace for an optical setup, so its
sessions share the observation-plane service, parameter policies and reference
store. Register the sessions in `SLMQtSessionGroup` with `add_session`.

- `session_keys()`, `session_items()` and `section_addresses()` enumerate
  sessions and physical section addresses.
- `session(slm_key)` and `resolve(SLMSectionAddress(slm_key, section_key))`
  return the owning session; `resolve` also validates the section key.
- `control_mode`, `can_change_control_mode` and `set_control_mode(mode)` expose
  coordinated Editor/Fast Config operation. Check the returned boolean.
- `list_measurement_observation_planes()`, `get_measurement_observation_plane()`
  and `select_measurement_observation_plane(name)` expose the shared measurement
  context. The selection method returns whether the selection changed, not
  whether physical optics were moved. `None` clears the selection; an invalid
  name or a conflicting active operation can raise an exception.

Selecting an observation plane does not move hardware, change the focal length
or recompute a hologram. The host owns those experimental transitions. A group
does not own or dispose its member sessions; the host manages their lifetimes.
Logical optical roles (e.g. wavelength/pattern roles) belong to the host, not
`SLMSectionAddress`.

## Host parameters

Use tuple paths, for example
`("patterns", "lens_phase", "params", "focal_mm")`. Discover supported paths
instead of assuming that a parameter exists on every section or target.

Permissions are workspace-wide and default to no access. Users configure them
in **Widget Settings → Parameter Policies**. `read` grants read access, `write`
also grants read access, and `none` hides the parameter from host discovery.
The independent save-review category (`alignment`, `normal`, `protected`)
does not grant permissions. Parameter availability depends on current section
state; linked lattice writes requiring coupled restoration are not supported.

The facade provides:

| Method | Contract |
| --- | --- |
| `catalog(section_key, include_unavailable=False)` | Authorized `(HostParameterEntry, HostParameterPolicy)` pairs, including current values for available entries. |
| `capability(section_key, path)` | A live `HostParameterCapability` or `None` for an unknown/unauthorized path. Inspect `can_read` and `can_write`; availability and permissions can change. |
| `get(section_key, path)` | Effective value in Editor mode. |
| `get_config(section_key, path)` | Saved baseline value, subject to permission and availability; requires a baseline. |
| `apply(section_key, changes, source=..., allow_unsaved_changes=False)` | Atomic validated update of a section. Requires Editor mode and a saved or loaded baseline; returns `HostParameterResult` with actual canonical values (`effective`), `changed_paths` and `warnings`. |
| `overrides(section_key)` | Readable active `HostParameterOverride` records with source, baseline and effective values. |
| `restore(section_key, paths)` | Restore specified active host overrides only; unrelated edits are preserved. |
| `restore_config(section_key, paths)` | Explicitly apply the saved baseline values, even if an earlier manual edit cleared the override. |
| `restore_protected(section_key)` | Restore active host overrides categorized as protected. |

The six public parameter types can be imported from `slmcore.host`:
`HostParameterEntry`, `HostParameterCapability`, `HostParameterResult`,
`HostParameterOverride`, `HostParameterChange` and `HostParameterConflictError`.
`HostParameterPolicy`, `HostParameterAccess` and `HostChangeCategory` are
available from `slmcore`. Do not construct or depend on a private resolver,
registry cache or Qt binding to perform these operations.

Example, assuming a configuration has been loaded/saved and a lens phase is
active and authorized for writing:

```python
from slmcore.host import HostParameterConflictError

path = ("patterns", "lens_phase", "params", "focal_mm")
section = "sec_0"
parameters = session.host_parameters
capability = parameters.capability(section, path)
if capability is not None and capability.can_write:
    try:
        result = parameters.apply(section, {path: 180.0}, source="Intermediate plane")
    except HostParameterConflictError:
        # Ask the user to resolve the existing manual edit before retrying.
        raise
    # Use the actual committed value, not just the requested value.
    focal_mm = result.effective[path]
```

A host write refuses to overwrite an existing unsaved manual change by default.
Use `allow_unsaved_changes=True` only after a deliberate host/user decision.
Manual edits can take ownership of an overridden parameter. Host writes and
restores update the live runtime and use the standard publication path; the
Qt facade also flushes pending editor edits and synchronizes the views. Check
results and exceptions; do not assume a parameter remains writable after a
previous capability check.

## Configuration and control mode

Editor mode exposes editable runtime state. Fast Config mode uses the saved
compiled frame; live parameter reads and writes are unavailable there. Entering
or leaving this mode may require abandoning or restoring editable state; check
`set_control_mode` and respect any confirmation/rejection. In Fast Config mode,
use `activate_compiled_config(path)` rather than full editor `load_config`.

Use `list_configs()`, `resolve_config_path(...)` and `current_config_path` to
resolve configs. The application session's `load_config` returns a
`ConfigLoadOutcome`; the Qt method returns a boolean and emits
`sigConfigurationLoaded(outcome)` after a commit. For workflows that cannot
accept partial recovery, pass `require_complete=True`. Calibration and correction
mismatch policies are explicit options; do not bypass them by editing the
runtime directly. Inspect outcome warnings and failed section information.

The saved configuration is the baseline for host overrides. A successful load
or save refreshes that baseline; an ordinary `save_config` persists the live
state, including any active overrides. Temporary host overrides alone do not
mark a configuration dirty. `configuration_change_report()` exposes the
review, including unexpected protected edits.

For an alignment save in Editor mode:

- Qt: `session.save_alignment_config(name, info="", overwrite=False)` restores
  temporary protected overrides through the Qt facade, checks the current CGH
  and recorded upload status, rejects unexpected protected edits, then saves.
- Headless: `session.prepare_alignment_save()` performs the restoration and
  checks; if successful, call `session.save_config(...)` without intervening
  changes. With `restore_protected=False`, the caller is responsible for doing
  the restoration first.

Restoration is a live state change, not a read-only preflight or rollback. It
can make a CGH stale; if validation fails, resolve the reported problem before
saving again. Ordinary alignment changes are not intentionally restored.

## Hardware and measurements

`SLMDeviceProvider` wraps the host's frame-upload callback and optional connect,
disconnect and live availability callbacks. The host owns hardware behavior,
including reporting actual device availability and raising errors when an
upload fails. Runtime updates, preview publication and physical upload are
separate events. A successful parameter write or configuration commit does not
guarantee physical upload (e.g. offline editing or deferred/disabled upload).

A `MeasurementProvider` implements `available_sources(section_key)`,
`preferred_source(section_key, available)` and
`acquire(section_key, source, *, metadata, on_result, on_error)`; `acquire` may
return a cancellation handle. The host selects the detector/acquisition behavior
and returns an `ImageMeasurement`, for example:

```python
from slmcore.host import create_image_measurement

# Inside the acquisition adapter, after obtaining the detector image:
measurement = create_image_measurement(
    image, source=source, detector=detector_name,
    pixel_size_um=pixel_size_um, metadata=metadata,
)
on_result(measurement)
```

Preserve request metadata, including acquisition observation context when
provided. The factory normalizes common image arrays to a finite, immutable 2D
measurement. The provider may invoke completion callbacks from any thread; the
Qt measurement adapter marshals them to the session thread.

## Notifications and threading

Qt session and group operations belong on their owning Qt thread. The
`host_parameters` facade and observation-plane API enforce this; queue calls
from other host threads. Headless `SLMSessionCallbacks` run in the calling or
executor context; the headless host must handle serialization and dispatch.

Key Qt notifications:

| Signal | Meaning |
| --- | --- |
| `sigHostParametersChanged(section_key, event)` | Parameter/override status changed; `event` is a `HostParameterChange`. Re-query capability/value rather than assuming an update was a new frame. |
| `sigHostParameterOperationFailed(section_key, error)` | Host parameter operation raised an exception. |
| `sigSectionSynchronized(section_key)` | Section UI synchronized. |
| `sigConfigurationLoaded(outcome)` | Editor configuration committed; can describe partial restoration. Frame publication may follow. |
| `sigControlModeChanged(mode)` | Editor/Fast Config mode changed (also on the group). |
| `sigMeasurementObservationPlaneChanged(plane)` | Shared measurement context changed (also on the group). |
| `sigObservationPlaneCatalogChanged()` | Observation catalog changed (also on the group). |
| `sigFrameChanged(frame)` | Published preview frame; not proof of hardware upload. |
| `sigUploadFailed(error)` | Device upload failed. |
| `sigCghComputingChanged(section_key, busy)` | CGH computation state changed. |
| `sigError(title, error)` / `sigWarning(title, details)` | Errors or warnings from session workflows. |

Also subscribe to the group catalog/session-added/session-removed signals when
maintaining external section selectors. Headless applications can use the
corresponding `SLMSessionCallbacks`, including `on_config_committed`,
`on_host_parameters_changed`, `on_frame_changed` and `on_upload_state_changed`.
Disconnect host listeners and dispose sessions when they are no longer needed.

## Deferred integration surface

Existing CGH, calibration and reference/feedback services continue to support
the reusable SLMCore UI and remain importable where already exposed. Version
0.2 does **not** define a supported host-driven reference capture, position
alignment or verification workflow API. In particular, do not automate CGH
window actions or rely on internal feedback state, cancellation semantics or
private Qt managers for such a workflow. Those operations will be designed
separately, without requiring the host to know SLMCore's UI internals.
