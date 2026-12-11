"""Generate matching private build settings and laptop keys for the wired gate."""

import argparse
import base64
import getpass
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


def basic_hash(user, password):
    credential = base64.b64encode(f"{user}:{password}".encode("ascii"))
    return hashlib.sha256(b"Basic " + credential).digest()


def key_declaration(name, key):
    return f"constexpr uint8_t {name}[] = {{{', '.join(map(str, key))}}};"


def generate(root, home_ssid="", home_password=""):
    wifi, operator, viewer = (secrets.token_urlsafe(24) for _ in range(3))
    keys = {name: secrets.token_bytes(32) for name in ("guest", "bridge", "camera")}
    keys.update(admin=basic_hash("operator", operator), viewer=basic_hash("viewer", viewer))
    lines = ["#pragma once", "#include <stdint.h>", "#define LOCAL_GATE_CONFIG 1", "namespace LocalGateConfig {"]
    for name, value in (("wifi", wifi), ("homeSsid", home_ssid), ("homePassword", home_password)):
        lines.append(f"constexpr char {name}[] = {json.dumps(value, ensure_ascii=False)};")
    for name, key in keys.items():
        lines.append(key_declaration(name, key))
    lines.append("}")
    env_values = {
        "SMARTHOME_WIFI_PASSWORD": wifi,
        "SMARTHOME_OPERATOR_PASSWORD": operator,
        "SMARTHOME_VIEWER_PASSWORD": viewer,
        "SMARTHOME_BRIDGE_KEY": keys["bridge"].hex(),
        "SMARTHOME_UART_CAMERA_KEY": keys["camera"].hex(),
    }
    return {
        root / "include" / "local_gate_config.h": "\n".join(lines) + "\n",
        root / ".env": "".join(f"{name}={value}\n" for name, value in env_values.items()),
    }


def validate_existing(root):
    lines = set((root / "include" / "local_gate_config.h").read_text(encoding="utf-8").splitlines())
    settings = {}
    for line in (root / ".env").read_text(encoding="utf-8-sig").splitlines():
        name, separator, value = line.partition("=")
        if separator:
            settings[name.strip()] = value.strip()
    expected = [
        f'constexpr char wifi[] = {json.dumps(settings["SMARTHOME_WIFI_PASSWORD"])};',
        key_declaration("admin", basic_hash("operator", settings["SMARTHOME_OPERATOR_PASSWORD"])),
        key_declaration("viewer", basic_hash("viewer", settings["SMARTHOME_VIEWER_PASSWORD"])),
        key_declaration("bridge", bytes.fromhex(settings["SMARTHOME_BRIDGE_KEY"])),
        key_declaration("camera", bytes.fromhex(settings["SMARTHOME_UART_CAMERA_KEY"])),
    ]
    if "namespace LocalGateConfig {" not in lines or not set(expected).issubset(lines):
        raise ValueError("The .env keys do not match the firmware build header.")


def upload_boards(root, hub_port, camera_port, led48):
    camera = "cam_face_stream_s3_uart_led48" if led48 else "cam_face_stream_s3_standalone_uart"
    for profile, port in (("esp32dev", hub_port), (camera, camera_port)):
        print(f"Uploading {profile} on {port}", flush=True)
        subprocess.run(
            [sys.executable, "-m", "platformio", "run", "-e", profile, "-t", "upload", "--upload-port", port],
            cwd=root, check=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home-ssid", default="", help="Optional trusted 2.4 GHz router SSID for remote setup")
    parser.add_argument("--replace", action="store_true", help="Rotate local keys and replace the old configuration")
    parser.add_argument("--upload", action="store_true", help="Upload both boards, reusing existing matching keys")
    parser.add_argument("--hub-port", default="COM3")
    parser.add_argument("--camera-port", default="COM8")
    parser.add_argument("--led48", action="store_true", help="Select the camera hardware with GPIO48 illumination")
    args = parser.parse_args()
    targets = (ROOT / "include" / "local_gate_config.h", ROOT / ".env")
    if args.upload and args.hub_port.casefold() == args.camera_port.casefold():
        parser.error("Select different ports for the hub and camera.")
    if len(args.home_ssid.encode("utf-8")) > 32 or not all(c.isprintable() for c in args.home_ssid):
        parser.error("The router SSID must contain at most 32 UTF-8 bytes and no control characters.")
    reuse = not args.replace and any(path.exists() for path in targets)
    if reuse:
        if not args.upload or args.home_ssid:
            parser.error("Configuration already exists. Back it up and pass --replace to change it.")
        try:
            validate_existing(ROOT)
        except (OSError, KeyError, ValueError):
            parser.error("The local .env and build header are incomplete or do not match. Back them up and run with --replace.")
        print("Reusing the existing matching keys.")
    else:
        password = getpass.getpass("Router Wi-Fi password: ") if args.home_ssid else ""
        if args.home_ssid and (not 8 <= len(password) <= 63 or any(not 32 <= ord(c) <= 126 for c in password)):
            parser.error("Use a router password containing 8 to 63 printable ASCII characters.")
        for path, content in generate(ROOT, args.home_ssid, password).items():
            with open(path, "w" if args.replace else "x", encoding="utf-8", newline="\n", opener=private_open) as output:
                output.write(content)
        print("Created private .env and include/local_gate_config.h.")
    if args.upload:
        try:
            upload_boards(ROOT, args.hub_port, args.camera_port, args.led48)
        except subprocess.CalledProcessError:
            parser.exit(1, "Upload stopped. Resolve the PlatformIO error and retry --upload with the same ports.\n")


def private_open(path, flags):
    return os.open(path, flags, 0o600)


if __name__ == "__main__":
    main()
