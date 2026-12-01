"""Offline transport checks; no DLL or hardware needed."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import os
import ctypes as C
from unittest.mock import Mock, patch
import numpy as np
from meadowlark_hdmi import MeadowlarkHDMI, phase_to_gray, _BlinkThread


class DriveTests(unittest.TestCase):
    def device(self, depth, shape, channel=0):
        dev = object.__new__(MeadowlarkHDMI)
        dev._simulated = False
        dev._worker = Mock()
        dev._worker.call.side_effect = lambda fn, *args: fn(*args)
        dev._window, dev._dll = True, Mock()
        dev.bit_depth, dev.shape, dev._channel = depth, shape, channel
        return dev

    def test_simulation_selection(self):
        for path, flag in [(None, True), (None, False), ('absent.lut', False)]:
            with self.subTest(path=path, flag=flag), patch('meadowlark_hdmi.C.CDLL') as dll:
                with MeadowlarkHDMI('absent_sdk', lut_path=path, use_hardware=flag, sim_bit_depth=10) as dev:
                    self.assertTrue(dev.simulated)
                    self.assertIsNone(dev.lut_path)
                    self.assertEqual(dev.write_phase(np.ones(dev.shape)), 1)
                dev.close()
                with self.assertRaises(RuntimeError):
                    dev.write_gray(np.zeros(dev.shape, np.uint8))
                dll.assert_not_called()

    def test_hardware_selection_does_not_fall_back(self):
        with TemporaryDirectory() as folder:
            with self.assertRaises(OSError):
                MeadowlarkHDMI(Path(folder) / 'missing_sdk', lut_path='selected.lut')
        with self.assertRaises(TypeError):
            MeadowlarkHDMI()

    @unittest.skipUnless(os.name == 'nt', 'Win32 window test')
    def test_idle_window_answers_cross_thread_messages(self):
        # No Blink DLL, hardware or visible window. SendMessageTimeout only
        # succeeds if the owning thread services messages while idle.
        from ctypes import wintypes as W
        u = C.WinDLL('user32', use_last_error=True)
        u.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD,
            C.c_int, C.c_int, C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, C.c_void_p]
        u.CreateWindowExW.restype = W.HWND
        u.DestroyWindow.argtypes = [W.HWND]
        u.SendMessageTimeoutW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM,
            W.UINT, W.UINT, C.POINTER(C.c_size_t)]
        u.SendMessageTimeoutW.restype = C.c_ssize_t
        worker = _BlinkThread()
        try:
            hwnd = worker.call(u.CreateWindowExW, 0, 'STATIC', 'test', 0, 0, 0,
                               10, 10, None, None, None, None)
            self.assertTrue(hwnd)
            try:
                result = C.c_size_t()
                self.assertTrue(u.SendMessageTimeoutW(hwnd, 0x000E, 0, 0, 2, 1500, C.byref(result)))
                self.assertEqual(result.value, 4)  # WM_GETTEXTLENGTH
            finally:
                worker.call(u.DestroyWindow, hwnd)
        finally:
            worker.stop()

    def test_load_lut(self):
        dev = self.device(10, (1, 1))
        dev._created = True
        with TemporaryDirectory() as folder:
            path = Path(folder, 'panel.lut')
            with self.assertRaises(FileNotFoundError):
                dev.load_lut(path)
            dev._dll.Load_lut.assert_not_called()
            path.touch()
            dev._dll.Load_lut.return_value = 1
            self.assertEqual(dev.load_lut(path), path.resolve())
            board, filename = dev._dll.Load_lut.call_args.args
            self.assertEqual(board, 0)
            self.assertIsInstance(filename, bytes)
            dev._dll.Load_lut.return_value = 0
            with self.assertRaises(RuntimeError):
                dev.load_lut(path)
            dev._dll.Store_lut.assert_not_called()

    def test_8bit(self):
        dev = self.device(8, (1, 3))
        dev.write_phase([[0, np.pi, 2*np.pi]])
        np.testing.assert_array_equal(dev._frame, [[0, 128, 0]])
        self.assertEqual(dev._frame.dtype, np.uint8)
        self.assertEqual(dev._dll.Write_image.call_args.args[-1], 1)
        with self.assertRaises(ValueError):
            dev.write_gray(np.zeros(dev.shape, np.uint16))

    def test_10bit_all_codes(self):
        codes = np.arange(1024, dtype=np.uint16).reshape(32, 32)
        for ch in (0, 1):
            dev = self.device(10, codes.shape, ch)
            dev.write_phase(codes * (2*np.pi/1024))
            frame = dev._frame
            self.assertTrue(frame.flags.c_contiguous)
            self.assertEqual(frame.dtype, np.uint8)
            np.testing.assert_array_equal(frame[..., ch], codes // 4)
            np.testing.assert_array_equal(frame[..., 1-ch], 0)
            np.testing.assert_array_equal(frame[..., 2], (codes % 4) * (1 if ch == 0 else 4))
            self.assertEqual(dev._dll.Write_image.call_args.args[-1], 0)

    def test_10bit_grayscale_compatibility_and_limits(self):
        dev = self.device(10, (1, 2))
        dev.write_gray(np.array([[1, 255]], np.uint8))
        np.testing.assert_array_equal(dev._frame[0, :, 0], [1, 255])
        np.testing.assert_array_equal(dev._frame[0, :, 2], 0)
        with self.assertRaises(ValueError):
            dev.write_gray(np.array([[1023, 1024]], np.uint16))
        self.assertEqual(phase_to_gray([[0]]).dtype, np.uint8)


if __name__ == '__main__':
    unittest.main()
