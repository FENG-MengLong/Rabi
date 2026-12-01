"""Small Windows driver for the Blink 1920 HDMI SDK ABI installed on this PC.

Single panel, board/display 0, native 8-bit or 10-bit input. Requires only NumPy and
Meadowlark's installed SDK. Not for PCIe or other Blink wrapper signatures.
Pass lut_path to load the calibration for your panel and wavelength on connect.
Pass lut_path=None or use_hardware=False for an in-memory SLM without Blink.
"""
import ctypes as C
from concurrent.futures import Future
from queue import Queue, Empty
from threading import Thread
import os
from pathlib import Path
import re

import numpy as np

DEFAULT_SDK = Path(r'C:\Program Files\Meadowlark Optics\Blink 1920 HDMI\SDK')
_BYTE_PTR = C.POINTER(C.c_ubyte)
# Check the adjacent vendor header before calling a potentially incompatible DLL.
_API = {
    'Create_SDK': ('void', '', None, []),
    'Delete_SDK': ('void', '', None, []),
    'GetSLMFound': ('int', '', C.c_int, []),
    'Load_lut': ('int', 'int board,char* file_path', C.c_int, [C.c_int, C.c_char_p]),
    'Get_Depth': ('int', 'int board', C.c_int, [C.c_int]),
    'GetChannel': ('int', 'int board', C.c_int, [C.c_int]),
    'Get_Width':  ('int', '', C.c_int, []),
    'Get_Height': ('int', '', C.c_int, []),
    'CreateRenderWindow': ('int', 'int CurrentDisplay', C.c_int, [C.c_int]),
    'CloseRenderWindow': ('void', 'int CurrentDisplay', None, [C.c_int]),
    'Write_image': ('int', 'int CurrentDisplay,unsigned char* image_data,int is_8_bit', C.c_int, [C.c_int, _BYTE_PTR, C.c_int]),
}


def phase_to_gray(phase, bit_depth=8):
    """Map radians modulo 2π to uint8 (256 levels) or uint16 (1024 levels).

    Assumes the active LUT spans one full phase turn at the laser wavelength.
    This does not measure or correct the optical response.
    """
    a = np.asarray(phase)
    if a.ndim != 2 or a.dtype.kind not in 'fiu' or not np.isfinite(a).all():
        raise ValueError('Expected a finite, real, 2-D phase array in radians')
    if bit_depth not in (8, 10):
        raise ValueError('bit_depth must be 8 or 10')
    levels = 2**bit_depth
    codes = np.rint(np.remainder(a.astype(np.float64), 2*np.pi) * (levels/(2*np.pi))) % levels
    return np.ascontiguousarray(codes, dtype=np.uint8 if bit_depth == 8 else np.uint16)


def _pack_10bit(codes, channel):
    # Blink 1920 HDMI User Manual: MSBs in R or G, LSB pair in B[1:0] or B[3:2].
    rgba = np.zeros((*codes.shape, 4), dtype=np.uint8)
    rgba[..., channel] = codes >> 2
    rgba[..., 2] = (codes & 3) << (2 * channel)
    rgba[..., 3] = 255
    return rgba


class _BlinkThread:
    """Own the SDK window and dispatch its Win32 messages between SDK calls."""
    def __init__(self):
        from ctypes import wintypes as W
        u = C.WinDLL('user32')
        # MSG in some Python versions omits the trailing lPrivate field.
        class Message(C.Structure):
            _fields_ = [('hwnd', W.HWND), ('message', W.UINT), ('wParam', W.WPARAM),
                        ('lParam', W.LPARAM), ('time', W.DWORD), ('pt', W.POINT),
                        ('lPrivate', W.DWORD)]
        ptr = C.POINTER(Message)
        u.PeekMessageW.argtypes = [ptr, W.HWND, W.UINT, W.UINT, W.UINT]
        u.TranslateMessage.argtypes = u.DispatchMessageW.argtypes = [ptr]
        u.DispatchMessageW.restype = C.c_ssize_t
        self._jobs = Queue()
        def run():
            msg = Message()
            while True:
                for _ in range(128):
                    if not u.PeekMessageW(C.byref(msg), None, 0, 0, 1):
                        break
                    u.TranslateMessage(C.byref(msg))
                    u.DispatchMessageW(C.byref(msg))
                try:
                    job = self._jobs.get(timeout=0.01)
                except Empty:
                    continue
                if job is None:
                    return
                func, args, future = job
                try:
                    future.set_result(func(*args))
                except BaseException as exc:
                    future.set_exception(exc)
        self._thread = Thread(target=run, name='Blink HDMI display', daemon=True)
        self._thread.start()

    def call(self, func, *args):
        future = Future()
        self._jobs.put((func, args, future))
        return future.result()

    def stop(self):
        self._jobs.put(None)
        self._thread.join()


class MeadowlarkHDMI:
    """Construct to connect. Use close() or a with block; operate on one thread."""
    _active = False

    def __init__(self, sdk_dir=DEFAULT_SDK, *, lut_path, use_hardware=True, sim_bit_depth=8):
        """Use Blink only when use_hardware=True and lut_path is not None.

        Otherwise simulate a 320 x 240 panel at sim_bit_depth without checking
        the SDK or LUT path. Hardware initialization errors are never masked.
        """
        if not isinstance(use_hardware, bool):
            raise TypeError('use_hardware must be True or False')
        self._simulated = lut_path is None or not use_hardware
        self.lut_path = None
        self._frame = None
        if self._simulated:
            if sim_bit_depth not in (8, 10):
                raise ValueError('sim_bit_depth must be 8 or 10')
            self.shape, self.bit_depth = (240, 320), sim_bit_depth
            self._channel = 0
            self._created = self._window = True
            self._print_connection_info()
            return
        if os.name != 'nt':
            raise OSError('The Blink HDMI SDK requires Windows')
        if MeadowlarkHDMI._active:
            raise RuntimeError('Close the existing Blink session before reconnecting')
        root = Path(sdk_dir).resolve(strict=True)
        header = (root / 'Blink_C_wrapper.h').read_text(encoding='ascii', errors='replace')
        compact = re.sub(r'\s+', '', header)
        for name, (ret, params, _, _) in _API.items():
            if f'{ret}{name}({params.replace(" ", "")});' not in compact:
                raise RuntimeError(f'Unsupported Blink SDK signature for {name}')
        self._dir = None
        self._created = self._window = False
        self._worker = _BlinkThread()
        MeadowlarkHDMI._active = True
        try:
            self._worker.call(self._open_hardware, root, lut_path)
            self._print_connection_info()
        except BaseException:
            self.close()
            raise

    def _open_hardware(self, root, lut_path):
        self._dir = os.add_dll_directory(str(root))
        try:
            self._dll = C.CDLL(str(root / 'Blink_C_wrapper.dll'))
            for name, (_, _, ret, args) in _API.items():
                f = getattr(self._dll, name)
                f.restype, f.argtypes = ret, args
            self._dll.Create_SDK()
            self._created = True
            if not self._dll.GetSLMFound():
                raise RuntimeError('Blink did not detect an SLM. Check power, HDMI and controller connection.')
            self.bit_depth = self._dll.Get_Depth(0)
            if self.bit_depth not in (8, 10):
                raise RuntimeError(f'Unsupported Blink bit depth: {self.bit_depth}')
            if self.bit_depth == 10:
                self._channel = self._dll.GetChannel(0)
                if self._channel not in (0, 1):
                    raise RuntimeError(f'10-bit HDMI requires red or green channel, got {self._channel}')
            self.shape = (self._dll.Get_Height(), self._dll.Get_Width())
            if min(self.shape) <= 0:
                raise RuntimeError(f'Invalid panel dimensions: {self.shape}')
            self._load_lut(lut_path)
            # Keep native statuses available; their semantics vary between SDKs.
            self.window_status = self._dll.CreateRenderWindow(0)
            self._window = True
        except BaseException:
            self._release_hardware()
            raise

    def _print_connection_info(self):
        height, width = self.shape
        mode = 'simulation' if self.simulated else 'hardware connected (board 0)'
        print(f'Meadowlark HDMI: {mode} | {width} x {height} px | '
              f'{self.bit_depth}-bit | LUT: {self.lut_path or "not loaded"}')

    @property
    def simulated(self):
        """True if this session uses an in-memory panel rather than Blink."""
        return self._simulated

    def load_lut(self, path):
        """Load a vendor .lut for board 0 without storing it in nonvolatile memory.

        Select the file for the panel serial number, bit depth and wavelength.
        Block the beam before changing calibration on an open session.
        """
        if not self._created:
            raise RuntimeError('SLM connection is closed')
        if self.simulated:
            return None  # No controller calibration to load in simulation.
        return self._worker.call(self._load_lut, path)

    def _load_lut(self, path):
        path = Path(path).expanduser().resolve(strict=True)
        if not path.is_file() or path.suffix.lower() != '.lut':
            raise ValueError(f'Expected a Meadowlark .lut file, got {path}')
        # The Windows vendor DLL accepts a narrow char* rather than wchar_t*.
        status = self._dll.Load_lut(0, str(path).encode('mbcs' if os.name == 'nt' else 'utf-8'))
        if status != 1:
            raise RuntimeError(f'Blink failed to load {path} (status {status})')
        self.lut_path = path
        return path

    def write_gray(self, gray):
        """Send uint8 grayscale, or native uint16 codes (0..1023) on a 10-bit panel.

        On 10-bit hardware uint8 inputs occupy the high 8 bits (code × 4).
        Returns the raw SDK Write_image status.
        """
        if not self._window:
            raise RuntimeError('SLM connection is closed')
        a = np.asarray(gray)
        if a.shape != self.shape:
            raise ValueError(f'Expected drive image of shape {self.shape}')
        if self.bit_depth == 8:
            if a.dtype != np.uint8:
                raise ValueError('8-bit drive codes must be uint8')
            self._frame = np.ascontiguousarray(a)
        else:
            if a.dtype == np.uint8:
                a = a.astype(np.uint16) << 2
            elif a.dtype != np.uint16 or a.max() > 1023:
                raise ValueError('Expected uint16 codes in 0..1023 or an 8-bit uint8 image')
            self._frame = _pack_10bit(a, self._channel)
        if self.simulated:
            self._frame = self._frame.copy()  # snapshot the submitted image
            return 1
        return self._worker.call(self._dll.Write_image, 0, self._frame.ctypes.data_as(_BYTE_PTR), int(self.bit_depth == 8))

    def write_phase(self, radians):
        """Quantize and display a phase mask in radians; return native status."""
        return self.write_gray(phase_to_gray(radians, self.bit_depth))

    def close(self):
        """Release resources; does not blank the beam or change the stored LUT."""
        if self.simulated:
            self._window = self._created = False
            self._frame = None
            return
        if self._worker is None:
            return
        try:
            self._worker.call(self._release_hardware)
        finally:
            self._worker.stop()
            self._worker = None
            MeadowlarkHDMI._active = False

    def _release_hardware(self):
        if self._dir is None:
            return
        try:
            try:
                if self._window:
                    self._dll.CloseRenderWindow(0)
            finally:
                if self._created:
                    self._dll.Delete_SDK()
        finally:
            self._window = self._created = False
            self._frame = None
            self._dir.close()
            self._dir = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
