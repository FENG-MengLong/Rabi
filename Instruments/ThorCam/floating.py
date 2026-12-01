"""Optional native desktop monitor. Tk UI stays on the main thread."""

import math

from .live import LiveStream
from .storage import output_path


class FloatingMonitor:
    """A non-modal window borrowing one Camera. Use %gui tk in local Jupyter."""

    _root = None  # hidden root shared by this monitor's Toplevel windows

    def __init__(self, camera, directory="./camera_data", preview_fps=8, exposure_us=10000):
        import tkinter as tk
        from tkinter import ttk
        from PIL import Image, ImageTk

        if not 0 < preview_fps <= 30:
            raise ValueError("preview_fps must be between 0 and 30")
        self._image_type, self._photo_type = Image, ImageTk.PhotoImage
        if FloatingMonitor._root is None:
            root = tk.Tk()
            root.withdraw()
            FloatingMonitor._root = root
        w = self.window = tk.Toplevel(FloatingMonitor._root)
        w.title(f"Zelux {camera.serial} — live monitor")
        w.protocol("WM_DELETE_WINDOW", lambda: self._handle(self.close))
        self.stream = LiveStream(camera)
        self._timer = self._previous = self._photo = None
        self._refresh_ms = max(1, round(1000 / preview_fps))

        panel = ttk.Frame(w, padding=6)
        panel.pack(fill="x")

        def field(row, col, label, initial, width=12):
            var = tk.StringVar(w, value=initial)
            ttk.Label(panel, text=label).grid(row=row, column=col, sticky="w")
            ttk.Entry(panel, textvariable=var, width=width).grid(row=row, column=col+1, sticky="ew")
            return var

        self.exposure = field(0, 0, "Exposure (µs)", exposure_us)
        self.gain = field(0, 2, "Gain index (blank: unchanged)", "")
        self.camera_fps = field(1, 0, "Camera FPS (0: unlimited)", 0)
        self.preview_fps = field(1, 2, "Preview FPS (max 30)", preview_fps)
        self.directory = field(2, 0, "Save folder", directory, 23)
        self.prefix = field(2, 2, "Filename prefix", f"zelux_{camera.serial}")
        self.video_fps = field(3, 0, "MP4 playback FPS", 20)
        self.format = tk.StringVar(w, value=".tif")
        ttk.Label(panel, text="Snapshot format").grid(row=3, column=2, sticky="w")
        ttk.Combobox(panel, textvariable=self.format, values=(".tif", ".png", ".npy"),
                     width=8, state="readonly").grid(row=3, column=3, sticky="ew")
        buttons = ttk.Frame(w)
        buttons.pack(fill="x")
        for label, action in (("Start / Apply", self.start), ("Stop", self.stop),
                              ("Snapshot", self.snapshot), ("Record MP4", self.start_recording),
                              ("Finish MP4", self.stop_recording)):
            ttk.Button(buttons, text=label, command=lambda fn=action: self._handle(fn)).pack(side="left")
        self.status = tk.StringVar(w, value="Stopped")
        self.message = tk.StringVar(w)
        ttk.Label(w, textvariable=self.status).pack(anchor="w")
        ttk.Label(w, textvariable=self.message, wraplength=600).pack(anchor="w")
        self.preview = ttk.Label(w, anchor="center")
        self.preview.pack(expand=True, fill="both")
        w.geometry("690x590")

    def show(self):
        self.window.lift()
        return self

    def _handle(self, action):
        try:
            action()
        except Exception as exc:
            if self.window is not None:
                self.message.set(str(exc))
            else:
                raise

    def start(self):
        if self.stream.recorder is not None:
            raise RuntimeError("Finish recording before applying acquisition settings.")
        exposure = int(self.exposure.get())
        gain = self.gain.get().strip()
        gain = int(gain) if gain else None
        fps, preview = float(self.camera_fps.get()), float(self.preview_fps.get())
        if exposure < 1 or not math.isfinite(fps) or fps < 0 or not 0 < preview <= 30:
            raise ValueError("Use positive exposure, nonnegative camera FPS and preview FPS in (0, 30].")
        if self.stream.running:
            self.stop()
        elif self._timer is not None:
            self.window.after_cancel(self._timer)
            self._timer = None
        self._previous = None
        self.stream.start(exposure_us=exposure, gain=gain, fps=fps or None)
        self._refresh_ms = max(1, round(1000 / preview))
        self.message.set("")
        self._refresh()

    def _refresh(self):
        self._timer = None
        if not self.stream.running:
            self.status.set(f"Stopped: {self.stream.error}" if self.stream.error else "Stopped")
            return
        try:
            frame = self.stream.latest
            if frame is not None and frame is not self._previous:
                image = self._image_type.fromarray(frame.preview())
                image.thumbnail((max(100, self.preview.winfo_width()), max(100, self.preview.winfo_height())))
                self._photo = self._photo_type(image, master=self.window)
                self.preview.configure(image=self._photo)
                self._previous = frame
            rec = self.stream.recorder
            recording = f" | MP4: {rec.written} written, {rec.dropped} dropped" if rec else ""
            self.status.set(f"Frames: {self.stream.frame_count} | {self.stream.fps:.1f} FPS"
                            f" | Gaps: {self.stream.frame_gaps}{recording}")
        except Exception as exc:
            self.stop()
            self.message.set(f"Preview failed: {exc}")
            return
        self._timer = self.window.after(self._refresh_ms, self._refresh)

    def stop(self):
        if self.window is None:
            return
        if self._timer is not None:
            self.window.after_cancel(self._timer)
            self._timer = None
        self.stream.stop()
        self.status.set("Stopped")

    def snapshot(self):
        path = output_path(self.directory.get(), self.prefix.get(), self.format.get())
        self.stream.save_snapshot(path)
        self.message.set(f"Saved: {path}")

    def start_recording(self):
        path = output_path(self.directory.get(), self.prefix.get(), ".mp4")
        self.stream.start_recording(path, fps=float(self.video_fps.get()))
        self.message.set(f"Recording: {path}")

    def stop_recording(self):
        recorder = self.stream.stop_recording()
        if recorder is not None:
            self.message.set(f"Saved: {recorder.path}")

    def close(self):
        if self.window is None:
            return
        try:
            self.stop()
        finally:
            if not self.stream.running:
                self.window.destroy()
                self.window = self._previous = self._photo = None
                root = FloatingMonitor._root
                if not root.winfo_children():
                    root.destroy()
                    FloatingMonitor._root = None
