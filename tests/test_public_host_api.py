"""The supported host imports must work without the optional Qt stack."""
import subprocess
import sys

import numpy as np


def test_host_exports_preserve_type_identity():
    from slmcore import host
    from slmcore.application import host_parameters
    from slmcore.core.measurement import create_image_measurement

    for name in (
        "HostParameterCapability", "HostParameterEntry", "HostParameterResult",
        "HostParameterOverride", "HostParameterChange", "HostParameterConflictError",
    ):
        assert name in host.__all__
        assert getattr(host, name) is getattr(host_parameters, name)
    assert host.create_image_measurement is create_image_measurement
    assert "create_image_measurement" in host.__all__
    assert host.create_image_measurement(np.zeros((2, 3)), source="test").image.shape == (2, 3)


def test_host_import_does_not_import_qt():
    subprocess.run([sys.executable, "-c", """
import sys
import slmcore
import slmcore.host
assert not any(name.split('.')[0] in ('qtpy', 'PyQt5', 'PyQt6', 'PySide2', 'PySide6')
               for name in sys.modules)
"""], check=True)
