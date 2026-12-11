# Wired camera setup

The ESP32 hub serves the dashboard directly. The ESP32-S3 camera connects to the laptop by USB-UART. Use a private demo network and keep the gate actuator disconnected for the first check.

## 1. Prepare the laptop and generate keys

Open PowerShell in the repository. Install PlatformIO and the bridge dependencies if they are missing.

```powershell
python -m pip install platformio pyserial opencv-python face-recognition
python .\tools\setup_gate.py
```

If you have earlier provisioning files, back up your private `.env` and run `python .\tools\setup_gate.py --replace`. This rotates the Wi-Fi, dashboard, bridge, camera, audit, and QR keys. Flash both boards after rotation. Existing guest passes and audit history are reset by the hub when the keys change.

The script creates an ignored `.env` and a private build header. Open `.env` locally to find `SMARTHOME_WIFI_PASSWORD` and `SMARTHOME_OPERATOR_PASSWORD`. Keep both files and your built binaries private.

**For TeamViewer**, keep the laptop on the client's internet connection. If you have only one network adapter, add `--home-ssid 'YOUR_ROUTER_WIFI'` to the setup command. It prompts for the router password without echoing it. Use a trusted 2.4 GHz network that allows clients to reach each other. The hub joins that router on boot. If the laptop has Ethernet or a spare Wi-Fi adapter, keep one adapter for TeamViewer and use the other to join `SmartHome-Net`.

## 2. Upload from PowerShell

Identify the ports with `python -m platformio device list`. Replace the port names if yours differ. Close serial monitors before uploading.

```powershell
python -m platformio run -e esp32dev -t upload --upload-port COM3
python -m platformio run -e cam_face_stream_s3_standalone_uart -t upload --upload-port COM8
```

Use `cam_face_stream_s3_uart_led48` instead for the GPIO48 illumination model. A standard upload picks up the generated keys. There is no separate NVS image to write. This workflow assumes boards that still accept standard USB uploads. Boards previously configured with release security eFuses require their established recovery process.

## 3. Start and test

1. On the hub's network, open `http://192.168.4.1`. If the hub joined your router, use the IP printed by the hub serial monitor at 115200 baud. Sign in as `operator` using the private dashboard password in `.env`.
2. In the dashboard, click **Sync Browser Time** to set the hub clock. Repeat after a hub reboot if no trusted clock source is available.
3. Run the bridge below. If you use the router, add `--hub http://YOUR_HUB_IP` with the actual private IPv4 address. The bridge opens its camera preview on the laptop, and the dashboard links to the laptop's local snapshot.

```powershell
python .\tools\laptop_face_bridge.py --uart-port COM8 --resolution qvga
```

4. Issue a one-entry guest pass. Verify the first presentation is accepted, the second is denied, and a fresh pass past its expiry is denied. Remove the phone from view between presentations. Enroll consented faces locally in the bridge and verify the liveness prompt before testing actuation.

The dashboard uses HTTP inside the trusted network. Keep the hub off public networks and do not forward its HTTP port. The hub access point uses a generated WPA2-AES password. Router-side Wi-Fi protection depends on the router's configuration.
