"""Generate matching private build settings and laptop keys for the wired gate."""

import argparse
import base64
import getpass
import hashlib
import json
import os
from pathlib import Path
import secrets


ROOT = Path(__file__).resolve().parents[1]


def basic_hash(user, password):
    credential = base64.b64encode(f"{user}:{password}".encode("ascii"))
    return hashlib.sha256(b"Basic " + credential).digest()


def generate(root, home_ssid="", home_password=""):
    wifi, operator, viewer = (secrets.token_urlsafe(24) for _ in range(3))
    keys = {name: secrets.token_bytes(32) for name in ("guest", "audit", "bridge", "camera")}
    keys.update(admin=basic_hash("operator", operator), viewer=basic_hash("viewer", viewer))
    lines = ["#pragma once", "#include <stdint.h>", "#define LOCAL_GATE_CONFIG 1", "namespace LocalGateConfig {"]
    for name, value in (("wifi", wifi), ("homeSsid", home_ssid), ("homePassword", home_password)):
        lines.append(f"constexpr char {name}[] = {json.dumps(value, ensure_ascii=False)};")
    for name, key in keys.items():
        lines.append(f"constexpr uint8_t {name}[] = {{{', '.join(map(str, key))}}};")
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home-ssid", default="", help="Optional trusted 2.4 GHz router SSID for remote setup")
    parser.add_argument("--replace", action="store_true", help="Rotate local keys and replace the old configuration")
    args = parser.parse_args()
    targets = (ROOT / "include" / "local_gate_config.h", ROOT / ".env")
    if not args.replace and any(path.exists() for path in targets):
        parser.error("Configuration already exists. Back it up and pass --replace to rotate the keys.")
    if len(args.home_ssid.encode("utf-8")) > 32 or not all(c.isprintable() for c in args.home_ssid):
        parser.error("The router SSID must contain at most 32 UTF-8 bytes and no control characters.")
    password = getpass.getpass("Router Wi-Fi password: ") if args.home_ssid else ""
    if args.home_ssid and (not 8 <= len(password) <= 63 or any(not 32 <= ord(c) <= 126 for c in password)):
        parser.error("Use a router password containing 8 to 63 printable ASCII characters.")
    for path, content in generate(ROOT, args.home_ssid, password).items():
        with open(path, "w" if args.replace else "x", encoding="utf-8", newline="\n", opener=private_open) as output:
            output.write(content)
    print("Created private .env and include/local_gate_config.h. Upload both boards using these matching keys.")


def private_open(path, flags):
    return os.open(path, flags, 0o600)


if __name__ == "__main__":
    main()
