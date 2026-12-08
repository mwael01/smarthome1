"""Import the existing wired provisioning credentials into a private .env."""

import argparse
import json
import os
from pathlib import Path
import re


UART_KEYS = ("SMARTHOME_GATEWAY_KEY", "SMARTHOME_BRIDGE_KEY", "SMARTHOME_UART_CAMERA_KEY")


def write_env(path, credentials):
    lines = []
    for name in UART_KEYS:
        value = credentials.get(name)
        if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
            raise ValueError(f"{name} must be a key from wired provisioning.")
        lines.append(f"{name}={value}\n")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as output:
        output.writelines(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("credentials", type=Path, help="Original private credentials.json")
    args = parser.parse_args()
    target = Path(__file__).resolve().parents[1] / ".env"
    try:
        credentials = json.loads(args.credentials.read_text(encoding="utf-8-sig"))
        if not isinstance(credentials, dict):
            raise ValueError("The credentials file must contain a JSON object.")
        write_env(target, credentials)
    except FileExistsError:
        parser.exit(1, "The local .env already exists. Move it to a private backup before importing.\n")
    except (OSError, UnicodeError, json.JSONDecodeError):
        parser.exit(1, "Could not read the credentials or create the local .env.\n")
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    print("Created the private .env for the bridge and Caddy.")


if __name__ == "__main__":
    main()
