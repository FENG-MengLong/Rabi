"""Local, single-user ThorCam demo. Run with: python thorcam_controller.py"""
import io
import json
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image
from Instruments.ThorCam import Camera, save_frame

ROOT = Path(__file__).resolve().parent
HOST = '127.0.0.1:8765'
SERIAL = '33834'


class Controller:
    def __init__(self):
        self.lock = threading.Lock()
        self.run = {'status': 'idle'}
        self.preview = None
        self.worker = None

    def start(self, count, exposure_us=10000):
        # Demo request bounds, not a claim about the camera's hardware range.
        if type(exposure_us) is not int or not 100 <= exposure_us <= 100000:
            raise ValueError('exposure_us must be an integer from 100 to 100000')
        if type(count) is not int or not 1 <= count <= 10:
            raise ValueError('frames must be an integer from 1 to 10')
        with self.lock:
            if self.worker and self.worker.is_alive():
                raise RuntimeError('Camera run already active')
            rid = uuid.uuid4().hex
            self.cancel = threading.Event()
            self.run = dict(id=rid, status='running', saved=0, frames=count,
                            camera=SERIAL, exposure_us=exposure_us, interval_s=2)
            self.preview = None
            self.worker = threading.Thread(target=self.acquire, args=(rid, count, exposure_us))
            self.worker.start()
            return self.run.copy()

    def stop(self, rid):
        with self.lock:
            if self.run.get('id') != rid:
                raise ValueError('Not the current run')
            if self.run['status'] == 'running':
                self.run['status'] = 'stopping'
                self.cancel.set()
            return self.run.copy()

    def acquire(self, rid, count, exposure_us):
        try:
            with Camera(SERIAL) as cam:
                for n in range(1, count + 1):
                    if self.cancel.is_set():
                        break
                    start = time.monotonic()
                    frame = cam.capture(exposure_us=exposure_us, timeout_s=2)
                    stamp = datetime.fromtimestamp(frame.host_time_ns / 1e9, timezone.utc).isoformat()
                    path = Path('demo_data', 'runs', rid, f'{n:03}.png')
                    save_frame(frame, ROOT / path)
                    image = Image.fromarray(frame.image.astype('float32'), mode='F')
                    image.thumbnail((720, 540))
                    lo, hi = image.getextrema()
                    image = image.point(lambda x: (x-lo)*255/max(hi-lo, 1)).convert('L')
                    buf = io.BytesIO()
                    image.save(buf, format='PNG')
                    with self.lock:
                        self.preview = buf.getvalue()
                        self.run.update(saved=n, retrieved_utc=stamp, latest_file=path.as_posix(),
                                        actual_exposure_us=frame.exposure_us)
                    if n < count:
                        self.cancel.wait(max(0, start + 2 - time.monotonic()))
            with self.lock:
                self.run['status'] = 'stopped' if self.cancel.is_set() else 'completed'
        except Exception as exc:
            with self.lock:
                self.run.update(status='failed', error=str(exc))


controller = Controller()


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, kind='application/json'):
        if kind == 'application/json':
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Frame-Options', 'DENY')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get('Host') != HOST:
            return self.reply(403, 'Use the loopback URL')
        if self.path == '/':
            return self.reply(200, (ROOT/'thorcam_dashboard.html').read_bytes(), 'text/html; charset=utf-8')
        with controller.lock:
            state = controller.run.copy()
            preview = controller.preview
        if self.path == '/status':
            return self.reply(200, state)
        if preview and self.path == f"/preview/{state['id']}/{state['saved']}":
            return self.reply(200, preview, 'image/png')
        self.reply(404, 'Not found')

    def do_POST(self):
        # No CORS; reject cross-origin browser requests. Trusted local clients only.
        if (self.headers.get('Host') != HOST or self.headers.get('Origin') not in (None, 'http://'+HOST)
                or self.headers.get('X-ThorCam') != 'demo'):
            return self.reply(403, 'Local controller client required')
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 <= size <= 256:
                raise ValueError('Invalid payload size')
            data = json.loads(self.rfile.read(size))
            if self.path == '/runs' and isinstance(data, dict) and set(data) in ({'frames'}, {'frames', 'exposure_us'}):
                return self.reply(202, controller.start(data['frames'], data.get('exposure_us', 10000)))
            if self.path == '/stop' and isinstance(data, dict) and set(data) == {'id'}:
                return self.reply(200, controller.stop(data['id']))
            raise ValueError('Unknown request')
        except ValueError as exc:
            self.reply(400, str(exc))
        except RuntimeError as exc:
            self.reply(409, str(exc))


if __name__ == '__main__':
    with ThreadingHTTPServer(('127.0.0.1', 8765), Handler) as server:
        print('ThorCam dashboard: http://127.0.0.1:8765/', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            with controller.lock:
                if controller.worker:
                    controller.cancel.set()
