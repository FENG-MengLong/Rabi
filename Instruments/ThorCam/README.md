# Thorlabs Zelux camera (Windows and Linux)

`Instruments.ThorCam` uses one acquisition implementation. The official
`thorlabs_tsi_sdk` package for the host OS loads the matching native libraries.
Importing this package or running `diagnostics()` does not open a camera.

## Setup

Use Python 3.10+ in the same environment as your script or notebook kernel.
Install NumPy for acquisition. For all optional features (Jupyter panel, PNG,
TIFF, MP4), use `python -m pip install -r Instruments/ThorCam/requirements.txt`
from the project root. If you already have OpenCV, do not install a second
OpenCV distribution in the same environment.

- **Windows:** Install the Thorlabs Zelux USB driver. In Device Manager, the
  camera should appear without a warning. Extract the Windows Scientific Camera
  Interfaces archive. From `SDK/Python Toolkit`, run
  `python -m pip install ./thorlabs_tsi_camera_python_sdk_package.zip`.
  The tested Windows x64 SDK 1.2.0 includes its native DLLs; do not copy DLLs
  into the project or change the system PATH.
- **Linux:** Install the wrapper from the **Linux** Scientific Camera Interfaces
  toolkit, not the Windows archive. Tested x86-64 SDK 1.2.0 includes its native
  libraries. For SDK releases that require an external library directory,
  configure the dynamic linker **before** starting Python/Jupyter. Install the
  vendor USB rules and reconnect the camera. `linux/99-thorlabs-zelux.rules`
  is an alternative for USB product `1313:4002` that grants **all local users**
  read/write access. Use it only if appropriate for the host; prefer a restricted
  group on shared machines. `diagnostics()` reports USB permissions if `lsusb`
  is installed.

Close ThorCam or any other application using the camera before discovery. If
using Jupyter, verify `sys.executable` and restart the kernel after installation.

## Capture

```python
from Instruments.ThorCam import Camera, diagnostics, list_cameras, save_frame

print(diagnostics())
print(list_cameras())
with Camera() as camera:  # or Camera("33834"); serial required if more than one
    frame = camera.capture(exposure_us=10000, timeout_s=2)
    print(frame.metadata())
    pixels = frame.image  # owned, read-only 2D array, original sensor precision
    # save_frame(frame, "camera_data/shot.tif")  # does not overwrite files
```

For external triggering, arm **before** starting the experiment sequence:

```python
with Camera() as camera:
    camera.configure(exposure_us=900, trigger="external")
    camera.arm()
    try:
        # Start the hardware trigger sequence here.
        frame = camera.read_frame(timeout_s=15)
    finally:
        camera.disarm()
```

A timeout does not discard queued frames or disarm the camera. `host_time_ns`
marks retrieval, not trigger time. Check trigger polarity/timing on your device.

## Live view and recording

`ThorCam_test.ipynb` opens a movable `FloatingMonitor` window with exposure, gain,
camera/preview FPS, snapshot and recording controls. Click **Start / Apply** to
start or change just that window. Each window is labeled by serial. In a local
Jupyter kernel, run `%gui tk` first (in a script, run the Tk main loop instead).
Two-camera example, after checking `list_cameras()`:

```python
from Instruments.ThorCam import Camera, FloatingMonitor

a = Camera("FIRST_SERIAL")
b = Camera("SECOND_SERIAL")
wa = FloatingMonitor(a).show()
wb = FloatingMonitor(b).show()
# Later, before exiting the notebook:
# wa.close(); wb.close(); a.close(); b.close()
```

Both cameras share one vendor SDK but have separate acquisition workers. Closing
a window stops only its stream and leaves its camera available for scripts.
Windows appear on the **kernel machine's desktop** and require Tk and Pillow;
on a headless/remote kernel use `LiveMonitor(camera).show()` for the existing
inline notebook widgets, or use `LiveStream(camera)` without widgets. Stop the monitor
before making script calls on the same camera; close the monitor before closing
that camera. Gain uses SDK index units, not dB. Exposure and FPS are subject to
the device limits. Preview refresh is independent of the acquisition rate.

NPY/TIFF/PNG snapshots preserve raw pixels; metadata is written alongside the
image. MP4 and preview use 8-bit grayscale (raw grayscale for Bayer sensors,
not demosaiced color). MP4 uses a bounded queue; queue drops, frame numbers and
playback FPS are recorded in the `.mp4.jsonl` sidecar. Do not use MP4 as a
lossless measurement format. Existing image/video and metadata files are not
overwritten.

## Testing

Run offline tests from the project root:

```text
python -B -m unittest discover -s Instruments/ThorCam/tests -v
```

The fake SDK tests include simulated external triggers; they don't verify an
actual external trigger pulse. The notebook has an explicit hardware opt-in.
