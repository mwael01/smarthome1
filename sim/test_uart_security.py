"""Local tests for the secured UART bridge transport and phone QR decoder."""

import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zlib
from unittest.mock import Mock, patch

import cv2

from tools.laptop_hub import SecureLaptopHubClient
from tools import laptop_uart_face_bridge
from tools.laptop_uart_face_bridge import FastFaceEngine
from tools.serial_camera import HEADER, MAGIC, FrameParser


class WiredSecurityTests(unittest.TestCase):
    def setUp(self):
        self.key = bytes(range(32))
        self.hub = SecureLaptopHubClient('http://192.168.4.1', self.key.hex(), 8080)
        self.hub._opener = Mock()
        self.token = 'SG1:' + '12' * 32

    def test_short_uart_command_uses_direct_hub_and_private_faces_directory(self):
        argv = ['laptop_face_bridge.py', '--uart-port', 'COM8', '--resolution', 'qvga']
        with tempfile.TemporaryDirectory() as app_data, patch.object(sys, 'argv', argv), \
                patch.dict(os.environ, {'LOCALAPPDATA': app_data, 'SMARTHOME_UART_CAMERA_KEY': self.key.hex(),
                                        'SMARTHOME_BRIDGE_KEY': self.key.hex()}, clear=True), \
                patch.object(laptop_uart_face_bridge, 'SecureLaptopHubClient') as hub, \
                patch.object(laptop_uart_face_bridge, 'FaceWorker') as worker, \
                patch.object(laptop_uart_face_bridge, 'LaptopFaceBridge') as bridge:
            laptop_uart_face_bridge.main()
            self.assertEqual(hub.call_args.args[0], "http://192.168.4.1")
            self.assertEqual(Path(worker.call_args.args[0]), Path(app_data) / 'SmartHome' / 'faces')
            self.assertEqual(bridge.call_args.args[0].port, 'COM8')
            bridge.return_value.run.assert_called_once_with()

    def test_guest_proof_is_bound_to_hub_challenge_and_token(self):
        self.hub = SecureLaptopHubClient('http://192.168.4.1', self.key.hex(), 8080)
        self.hub._opener = Mock()
        nonce = '42' * 16
        self.hub._opener.open.side_effect = [io.BytesIO(nonce.encode()), io.BytesIO()]
        self.hub._post('guest', 1, {'token': self.token})
        challenge, event = self.hub._opener.open.call_args_list
        self.assertTrue(challenge.args[0].full_url.endswith('/api/uart/challenge'))
        expected_proof = hmac.new(self.key, b'uart-challenge-v1', hashlib.sha256).hexdigest()
        self.assertEqual(challenge.args[0].get_header('X-gate-bridge'), expected_proof)
        wire = f'Q:{self.token}'
        tag = hmac.new(self.key, f'{nonce}:{wire}'.encode(), hashlib.sha256).hexdigest()
        self.assertEqual(event.args[0].data, f'{tag}:{wire}'.encode())

    def test_unverified_faces_and_continuous_qr_are_not_queued(self):
        now = time.monotonic()
        self.hub.observe({'result': 'recognized', 'livenessVerified': False}, now)
        self.assertIsNone(self.hub._verdict)

        self.hub.observe({'result': 'recognized', 'livenessVerified': True}, now)
        self.assertEqual(self.hub._verdict[1]['result'], 'recognized')
        self.hub.observe({'result': 'guest', 'token': self.token}, now)
        self.assertEqual(self.hub._verdict[1]['token'], self.token)
        self.hub._verdict = None
        self.hub.observe({'result': 'guest', 'token': self.token}, now)
        self.assertIsNone(self.hub._verdict)

    def test_direct_bridge_exchange_over_loopback(self):
        key = self.key
        nonce = "42" * 16
        challenge_proof = hmac.new(key, b"uart-challenge-v1", hashlib.sha256).hexdigest()
        token = self.token
        decisions = []

        class HubFixture(BaseHTTPRequestHandler):
            def do_GET(self):
                authorized = self.path == "/api/uart/challenge" and hmac.compare_digest(
                    self.headers.get("X-Gate-Bridge", ""), challenge_proof)
                self.send_response(200 if authorized else 403)
                self.end_headers()
                if authorized:
                    self.wfile.write(nonce.encode("ascii"))

            def do_POST(self):
                tag, _, payload = self.rfile.read(int(self.headers["Content-Length"])).decode("ascii").partition(":")
                expected = hmac.new(key, f"{nonce}:{payload}".encode("ascii"), hashlib.sha256).hexdigest()
                authorized = self.path == "/api/uart/event" and hmac.compare_digest(tag, expected)
                if authorized:
                    decisions.append(payload)
                self.send_response(204 if authorized else 403)
                self.end_headers()

            def log_message(self, *_):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), HubFixture) as server:
            worker = threading.Thread(target=server.serve_forever)
            worker.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}"
                with self.assertRaises(urllib.error.HTTPError) as denied:
                    urllib.request.urlopen(url + "/api/uart/challenge", timeout=2)
                self.assertEqual(denied.exception.code, 403)
                denied.exception.close()
                SecureLaptopHubClient(url, key.hex(), 8080)._post("guest", 1, {"token": token})
                self.assertEqual(decisions, ["Q:" + token])
            finally:
                server.shutdown()
                worker.join()

    def test_wired_frames_require_session_authentication_and_increasing_sequence(self):
        nonce = bytes(range(16))
        jpeg = b"\xff\xd8fixture\xff\xd9"
        header = HEADER.pack(MAGIC, len(jpeg), 10, 123, 320, 240, 0)
        checksum = zlib.crc32(jpeg, zlib.crc32(header[:-4]))
        frame = HEADER.pack(MAGIC, len(jpeg), 10, 123, 320, 240, checksum) + jpeg
        tag = hmac.new(self.key, nonce + frame, hashlib.sha256).digest()
        parser = FrameParser(self.key, nonce)
        self.assertEqual(list(parser.feed(frame[:18])), [])
        self.assertEqual([x.jpeg for x in parser.feed(frame[18:] + tag)], [jpeg])
        self.assertEqual(list(parser.feed(frame + tag)), [])
        self.assertEqual(list(FrameParser(self.key, bytes(16)).feed(frame + tag)), [])
        self.assertEqual(list(FrameParser(self.key, nonce).feed(frame)), [])

    def test_qr_decoding_from_a_uart_jpeg_precedes_face_analysis(self):
        engine = FastFaceEngine.__new__(FastFaceEngine)
        engine.analyze_frame = Mock(side_effect=AssertionError('QR frame entered face analysis'))
        qr = cv2.QRCodeEncoder_create().encode(self.token)
        qr = cv2.copyMakeBorder(qr, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
        qr = cv2.resize(qr, None, fx=6, fy=6, interpolation=cv2.INTER_NEAREST)
        ok, jpg = cv2.imencode('.jpg', qr)
        self.assertTrue(ok)
        self.assertEqual(engine.analyze_jpeg(jpg.tobytes())['token'], self.token)
