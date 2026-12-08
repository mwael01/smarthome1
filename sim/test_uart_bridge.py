"""Exercise the laptop UART bridge with a fake camera and a loopback hub."""

from collections import deque
import errno
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
import urllib.error
import urllib.parse
import urllib.request
import zlib

import cv2
import numpy as np

from tools.camera_stream import iter_jpegs
from tools.laptop_uart_face_bridge import (
    DEFAULT_TOLERANCE,
    FastFaceEngine,
    LaptopFaceBridge,
    MARGIN,
    OVERLAY_MAX_AGE,
)
from tools.laptop_hub import DEFAULT_PREVIEW_PORT, FRAME_MAX_AGE, LaptopHubClient, make_preview_server
from tools.serial_camera import HEADER, MAGIC, SerialCamera


class TestUartBridge(unittest.TestCase):
    def test_serial_preview_renders_waiting_and_live_frames(self):
        client = SerialCamera("COM5", 2_000_000, "qvga", 16)
        bridge = LaptopFaceBridge(client, engine=None, hub=None)
        frame = np.zeros((240, 320, 3), dtype=np.uint8)

        with patch("tools.laptop_uart_face_bridge.cv2.putText", wraps=cv2.putText) as draw_text:
            waiting = bridge.draw_hud(None, {}, 0.0)
            live = bridge.draw_hud(frame, {}, 30.0, (640, 480), rx_fps=32.0, ai_fps=7.0)

        self.assertEqual(waiting.shape, (720, 960, 3))
        self.assertEqual(live.shape, (480, 640, 3))
        labels = [call.args[1] for call in draw_text.call_args_list]
        self.assertIn("COM5 (2000000 baud)", labels)
        self.assertIn("320x240  |  RX 32.0 FPS  |  Preview 30.0 FPS  |  AI 7.0 FPS", labels)

    def test_preview_continues_while_recognition_waits(self):
        _, encoded = cv2.imencode(".jpg", np.zeros((240, 320, 3), dtype=np.uint8))
        jpeg = encoded.tobytes()
        analysis_started = threading.Event()
        release_analysis = threading.Event()

        class Camera:
            description = "Simulated serial camera"

            def iter_jpegs(self, *, stop):
                while not stop.wait(0.025):
                    yield jpeg

        class Engine:
            def analyze_jpeg(self, jpeg):
                analysis_started.set()
                release_analysis.wait()
                return {"result": "no_face"}

        bridge = LaptopFaceBridge(Camera(), Engine(), Mock())
        images = []
        draw_hud = bridge.draw_hud

        def draw(image, *args, **kwargs):
            if image is not None and analysis_started.is_set():
                images.append(image)
                if len(images) >= 12:
                    bridge.stop()
            return draw_hud(image, *args, **kwargs)

        workers = [threading.Thread(target=run) for run in
                   (bridge._stream_reader_loop, bridge._analysis_loop)]
        deadline = threading.Timer(3.0, bridge.stop)
        for worker in workers:
            worker.start()
        deadline.start()
        try:
            with (
                patch.multiple(cv2, namedWindow=Mock(), resizeWindow=Mock(), imshow=Mock(),
                               getWindowProperty=Mock(return_value=1),
                               getWindowImageRect=Mock(return_value=(0, 0, 640, 480)),
                               waitKey=Mock(return_value=-1)),
                patch.object(bridge, "draw_hud", side_effect=draw),
            ):
                bridge._preview_loop()
            self.assertEqual(len(images), 12)
            self.assertEqual(len({id(image) for image in images}), 12)
            self.assertEqual(bridge._analyzed_count, 0)
        finally:
            deadline.cancel()
            bridge.stop()
            release_analysis.set()
            for worker in workers:
                worker.join(timeout=1.0)
        bridge.hub.observe.assert_called_once()
        self.assertEqual(bridge.hub.observe.call_args.args[0], {})

    def test_explicit_preview_port_reports_permission_error(self):
        error = PermissionError(errno.EACCES, "Access denied")
        with patch("tools.laptop_hub.ThreadingHTTPServer", side_effect=error) as listen:
            with self.assertRaisesRegex(OSError, r"127\.0\.0\.1:8081.*Omit --preview-port"):
                make_preview_server("127.0.0.1", 8081, lambda: (None, 0))
        listen.assert_called_once()

    def test_direct_preview_and_feedback_recover_independently(self):
        _, image = cv2.imencode(".jpg", np.zeros((240, 320, 3), dtype=np.uint8))
        jpeg = image.tobytes()
        camera_online = threading.Event()
        camera_online.set()
        posts = deque()
        observations = deque()
        serial_commands = deque()
        preview_port_attempts = []

        class Camera:
            port = "TEST"
            sequence = 0
            in_waiting = 0

            def __enter__(self):
                if not camera_online.is_set():
                    raise OSError("Camera unplugged")
                return self

            def __exit__(self, *args):
                pass

            def write(self, data):
                serial_commands.append(data)
                return len(data)

            def read(self, _):
                time.sleep(0.03)
                if not camera_online.is_set():
                    raise OSError("Camera unplugged")
                Camera.sequence += 1
                seq = Camera.sequence
                header = HEADER.pack(MAGIC, len(jpeg), seq, seq * 30000, 320, 240, 0)[:-4]
                checksum = zlib.crc32(jpeg, zlib.crc32(header))
                return header + checksum.to_bytes(4, "little") + jpeg

        class Engine:
            faces_dir = "."
            known_names = ["Tester"]
            result = "no_face"

            def analyze_jpeg(self, jpeg):
                self_result = self.result
                observations.append(self_result)
                return {"result": self_result, "name": "Tester", "confidence": 0.9,
                        "matchId": 0 if self_result == "recognized" else -1}

        class Hub(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"])).decode("ascii")
                posts.append((self.path, urllib.parse.parse_qs(body)))
                try:
                    self.send_response(200)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                except (BrokenPipeError, ConnectionResetError):
                    pass  # A queued request can expire during the simulated outage.

        def wait_for(predicate):
            deadline = time.monotonic() + 7
            while time.monotonic() < deadline:
                if predicate():
                    return
                time.sleep(0.025)
            self.fail("Timed out waiting for integrated camera state")

        def posted(event, online="1"):
            return any(path == "/api/laptop/event"
                       and args["event"] == [event] and args["online"] == [online]
                       for path, args in tuple(posts))

        def bind_preview(address, handler):
            preview_port_attempts.append(address[1])
            if address[1] == DEFAULT_PREVIEW_PORT:
                error = OSError("Access denied")
                error.winerror = 10013
                raise error
            return ThreadingHTTPServer(address, handler)

        with ThreadingHTTPServer(("127.0.0.1", 0), Hub) as hub:
            engine = Engine()
            client = SerialCamera("TEST", 2_000_000, "qvga", 16)
            publisher = LaptopHubClient(f"127.0.0.1:{hub.server_port}", "127.0.0.1", None)
            bridge = LaptopFaceBridge(client, engine, publisher, show_gui=False)
            hub_thread = threading.Thread(target=hub.serve_forever, daemon=True)
            bridge_thread = threading.Thread(target=bridge.run, daemon=True)
            with (
                patch("tools.serial_camera.open_camera_port", return_value=Camera()),
                patch("tools.laptop_hub.ThreadingHTTPServer", side_effect=bind_preview),
            ):
                bridge_thread.start()
                try:
                    wait_for(lambda: bridge._stream_state()[0])
                    self.assertEqual(preview_port_attempts, [DEFAULT_PREVIEW_PORT, 0])
                    base = f"http://127.0.0.1:{publisher.preview_port}"
                    # The laptop serves video while the hub is still offline.
                    with urllib.request.urlopen(base + "/stream", timeout=2) as response:
                        frames = iter_jpegs(response)
                        self.assertEqual(next(frames), jpeg)
                        self.assertEqual(next(frames), jpeg)
                    wait_for(lambda: serial_commands.count(b"\nSTART qvga 16\n") >= 2)

                    hub_thread.start()
                    wait_for(lambda: posted("heartbeat"))
                    engine.result = "unknown"
                    wait_for(lambda: posted("unknown"))
                    self.assertGreaterEqual(observations.count("unknown"), 3)
                    engine.result = "recognized"
                    wait_for(lambda: posted("recognized"))
                    event = next(args for _, args in tuple(posts) if args["event"] == ["recognized"])
                    self.assertEqual(event["port"], [str(publisher.preview_port)])
                    self.assertEqual(event["matchId"], ["0"])

                    post_count = len(posts)
                    camera_online.clear()
                    wait_for(lambda: any(args["event"] == ["heartbeat"] and args["online"] == ["0"]
                                         for _, args in tuple(posts)[post_count:]))
                    with self.assertRaises(urllib.error.HTTPError) as offline:
                        urllib.request.urlopen(base + "/preview.jpg", timeout=2)
                    with offline.exception as response:
                        self.assertEqual(response.code, 503)

                    engine.result = "no_face"
                    camera_online.set()
                    wait_for(lambda: bridge._stream_state()[0])
                    wait_for(lambda: any(args["online"] == ["1"] and args["version"] != event["version"]
                                         for _, args in tuple(posts)))
                    with urllib.request.urlopen(base + "/preview.jpg", timeout=2) as response:
                        self.assertEqual(response.read(), jpeg)
                    self.assertEqual(sum(args["event"] == ["recognized"] for _, args in tuple(posts)), 1)
                finally:
                    bridge.stop()
                    bridge_thread.join(timeout=3)
                    if hub_thread.is_alive():
                        hub.shutdown()
                        hub_thread.join(timeout=3)
                self.assertFalse(bridge_thread.is_alive())
                self.assertIn(b"\nSTOP\n", serial_commands)

    def test_overlay_max_age_matches_frame_max_age(self):
        self.assertEqual(OVERLAY_MAX_AGE, FRAME_MAX_AGE)
        self.assertEqual(DEFAULT_TOLERANCE, 0.6)
        self.assertEqual(MARGIN, 0.06)

    def test_fast_face_engine_restores_grouped_median_and_fallback_detection(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            for fname in ("khaled-naser-1.jpeg", "khaled-naser-2.jpeg", "khaled-niazy-1.jpeg"):
                cv2.imwrite(os.path.join(tmpdir, fname), np.zeros((40, 40, 3), dtype=np.uint8))

            fake_encodings = {
                "khaled-naser-1.jpeg": np.pad(np.array([0.0, 0.0]), (0, 126)),
                "khaled-naser-2.jpeg": np.pad(np.array([0.1, 0.0]), (0, 126)),
                "khaled-niazy-1.jpeg": np.pad(np.array([1.0, 0.0]), (0, 126)),
            }
            calls = []

            class FakeFaces:
                @staticmethod
                def load_image_file(path):
                    return os.path.basename(path)

                @staticmethod
                def face_locations(rgb, number_of_times_to_upsample=1):
                    calls.append(number_of_times_to_upsample)
                    if number_of_times_to_upsample == 1:
                        return []
                    return [(10, 90, 90, 10), (20, 200, 100, 120)]

                @staticmethod
                def face_encodings(img, known_face_locations=None):
                    if isinstance(img, str):
                        return [fake_encodings[img]]
                    if len(known_face_locations) == 1:
                        return [np.pad(np.array([0.05, 0.0]), (0, 126))]
                    # First face is unknown/far, second face matches khaled-naser clearly.
                    return [np.pad(np.array([5.0, 0.0]), (0, 126)), np.pad(np.array([0.05, 0.0]), (0, 126))]

                @staticmethod
                def face_distance(refs, encoding):
                    return np.array([float(np.linalg.norm(ref - encoding)) for ref in refs])

            engine = FastFaceEngine(tmpdir, faces_module=FakeFaces())
            self.assertEqual(engine.known_names, ["khaled-naser", "khaled-niazy"])
            self.assertEqual(len(engine.known["khaled-naser"]), 2)

            frame = np.zeros((240, 320, 3), dtype=np.uint8)
            verdict = engine.analyze_frame(frame)
            self.assertEqual(calls, [1, 0])
            self.assertEqual(verdict["result"], "recognized")
            self.assertEqual(verdict["name"], "Khaled Naser")
            self.assertEqual(verdict["matchId"], 0)
            self.assertEqual(len(verdict["faces"]), 2)
            self.assertEqual(verdict["faces"][0]["result"], "unknown")
            self.assertEqual(verdict["faces"][1]["result"], "recognized")

            # Incremental enrollment saves khaled-naser-3.npy without overwriting existing photos.
            self.assertTrue(engine.enroll(frame, [10, 10, 90, 90], "Khaled Naser"))
            self.assertTrue(os.path.isfile(os.path.join(tmpdir, "khaled-naser-3.npy")))
            engine.load_known_faces()
            self.assertEqual(len(engine.known["khaled-naser"]), 3)


if __name__ == "__main__":
    unittest.main()
