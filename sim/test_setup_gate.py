"""Verify the quick setup workflow without writing to connected hardware."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import setup_gate


class GateSetupTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        (self.root / "include").mkdir()

    def run_setup(self, *args):
        with patch.object(setup_gate, "ROOT", self.root), patch.object(sys, "argv", ["setup_gate.py", *args]):
            setup_gate.main()

    def test_one_command_generates_matching_keys_and_uploads_both_profiles(self):
        with patch.object(setup_gate.subprocess, "run") as run:
            self.run_setup("--upload", "--led48")
        setup_gate.validate_existing(self.root)
        commands = [call.args[0][3:] for call in run.call_args_list]
        self.assertEqual(commands, [
            ["run", "-e", "esp32dev", "-t", "upload", "--upload-port", "COM3"],
            ["run", "-e", "cam_face_stream_s3_uart_led48", "-t", "upload", "--upload-port", "COM8"],
        ])

    def test_failed_upload_can_be_retried_without_rotating_keys(self):
        with patch.object(setup_gate.subprocess, "run", side_effect=subprocess.CalledProcessError(1, ["pio"])):
            with self.assertRaises(SystemExit) as failure:
                self.run_setup("--upload")
            self.assertEqual(failure.exception.code, 1)
        env = self.root / ".env"
        original = env.read_bytes()
        with patch.object(setup_gate.subprocess, "run") as run:
            self.run_setup("--upload")
            self.assertEqual(run.call_count, 2)
        self.assertEqual(env.read_bytes(), original)
        with env.open("a", encoding="ascii") as output:
            output.write("SMARTHOME_BRIDGE_KEY=" + "01" * 32 + "\n")
        with patch.object(setup_gate.subprocess, "run") as run:
            with self.assertRaises(SystemExit):
                self.run_setup("--upload")
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
