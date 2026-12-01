"""Lazy vendor SDK loading and read-only, platform-specific setup diagnostics."""

import importlib.util
import os
from pathlib import Path
import platform
import subprocess
import sys


class SDKUnavailable(RuntimeError):
    """The vendor Python wrapper or its native libraries are unavailable."""


_SETUP = {
    "Windows": "Install the Zelux USB driver and the Windows Scientific Camera Interfaces Python SDK.",
    "Linux": "Install the Linux Camera SDK, configure its native library path if needed, and check USB permissions.",
}


def load_sdk():
    system = platform.system()
    if system not in _SETUP:
        raise SDKUnavailable(f"Unsupported camera platform: {system}. Use Windows or Linux.")
    # The vendor's platform-specific wheel locates its native libraries itself.
    try:
        from thorlabs_tsi_sdk.tl_camera import TLCameraSDK, OPERATION_MODE
    except (ImportError, OSError) as exc:
        raise SDKUnavailable(
            f"Cannot import thorlabs_tsi_sdk in {sys.executable}. {_SETUP[system]}"
        ) from exc
    return TLCameraSDK, OPERATION_MODE


def open_sdk():
    factory, modes = load_sdk()
    try:
        return factory(), modes
    except (OSError, RuntimeError) as exc:
        raise SDKUnavailable(
            f"The Thorlabs native SDK could not start. {_SETUP[platform.system()]} "
            f"Vendor error: {exc}"
        ) from exc


def diagnostics() -> dict:
    """Inspect software and USB permissions without opening the camera."""
    packages = ("thorlabs_tsi_sdk", "numpy", "ipywidgets", "PIL", "tifffile", "cv2")
    result = {
        "python": sys.executable,
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "packages": {name: importlib.util.find_spec(name) is not None for name in packages},
    }
    system = platform.system()
    result["setup"] = _SETUP.get(system, "Unsupported platform; use Windows or Linux.")
    if system != "Linux":
        return result
    result["LD_LIBRARY_PATH"] = os.environ.get("LD_LIBRARY_PATH", "")
    try:
        usb = subprocess.run(
            ["lsusb", "-d", "1313:"], capture_output=True, text=True, timeout=5
        )
        result["thorlabs_usb"] = usb.stdout.strip() or "No Thorlabs USB device found"
        devices = []
        for line in usb.stdout.splitlines():
            parts = line.split()
            path = Path("/dev/bus/usb") / parts[1] / parts[3].rstrip(":")
            devices.append({"path": str(path), "read_write_access": os.access(path, os.R_OK | os.W_OK)})
        result["usb_permissions"] = devices
    except (OSError, subprocess.TimeoutExpired) as exc:
        result["thorlabs_usb"] = str(exc)
    return result
