# Secured UART camera deployment

The ESP32-S3 sends JPEGs over USB-UART. The laptop runs face liveness and guest QR decoding. The hub validates each signed laptop decision against a fresh challenge and applies the same guest expiration, usage, revocation, tamper, lockdown, and audit controls as the other input paths. The secured hub remains the only hub build.

1. Build the hub with `pio run -e esp32dev`. Build the wired camera with `pio run -e cam_face_stream_s3_standalone_uart`, or use `cam_face_stream_s3_uart_led48` for the board with illumination on GPIO48.
2. Provision the hub per `SECURITY_DEPLOYMENT.md`, using `tools/provision_gate.py --wired` with the hub and gateway MAC addresses and a reachable NTP server. Install the hub NVS image containing the dedicated `uartkey`. Copy the generated private `.env` to the repository root. It contains the gateway, laptop bridge, and UART camera keys. For boards already provisioned, import the original keys with `python tools/configure_uart_env.py PATH_TO_PRIVATE_CREDENTIALS_JSON`. This creates the local file without re-provisioning either board. Keep `.env` private. The hub uses the UART bridge for camera decisions when that key is present.
3. Run Caddy on the laptop, using `caddy run --config Caddyfile.uart --adapter caddyfile --envfile .env`. Configure `smart-home.home.arpa` and trust the local CA as described in the deployment guide. Keep the hub's HTTP backend on the isolated device network.
4. Install the laptop bridge dependencies, then run `python tools/laptop_face_bridge.py --uart-port COM5 --resolution qvga`. With no `--ca`, the bridge uses the system trust store. With no `--faces-dir`, Windows uses `%LOCALAPPDATA%\SmartHome\faces`. Set `SMARTHOME_GATEWAY_CA` and `SMARTHOME_FACES_DIR` in `.env`, or pass them as command-line options. Environment variables take precedence over `.env`. Keep the enrollment directory on a private, encrypted volume restricted to the operator account. The bridge preview listens on the loopback interface on port 8080. Keep Caddy's preview upstream and the bridge port in agreement.
5. Enroll consented faces locally at the laptop. New enrollments save embeddings. Import old photos only from the private enrollment directory when a migration requires them. For entry, follow the random head turn and return to center prompt. Hold a guest QR in front of the camera until it is read. Remove it before presenting it again. The hub continues to own the access decision.

Initialize the camera NVS with the generated `uartcam.csv`. The bridge renews the serial nonce every second and verifies the HMAC and sequence of every JPEG before it can reach QR decoding or face recognition. The Secure Boot V2 release workflow covers the ESP32 hub. The ESP32-S3 camera still requires its own secure boot, encrypted key storage, debug lock, and signed update validation before production deployment. Bench provisioning may use a throwaway key.

## Fresh Windows bench setup

After uploading both firmware builds and writing their matching NVS images, reboot both boards normally. Run the launcher from an **administrator PowerShell** under your own Windows account. Close any serial monitor using the camera.

```powershell
PowerShell -NoProfile -ExecutionPolicy Bypass -File .\tools\start_uart_bench.ps1 -CameraPort COM8
```

Use the camera’s actual COM port. If you named the Wi-Fi adapter something other than `Wi-Fi`, add `-Wifi 'Adapter Name'`. Add `-PrivateDirectory PATH` if you provisioned outside `%LOCALAPPDATA%\SmartHome\wired-bench`. Add `-CheckOnly` to validate the private credentials and Caddy config without changing network or service settings.

The launcher creates the ignored `.env` if needed, installs and connects the Wi-Fi profile, assigns `192.168.4.2`, enables the Windows NTP provider, installs a firewall rule restricted to the hub, adds the hosts entry, and starts the gateway and bridge. It checks hub reachability and waits for Caddy to return the dashboard’s HTTPS authentication challenge. Sign in at `https://smart-home.home.arpa` as `operator` using the password in the private `credentials.json`. Gateway logs go under the private provisioning directory’s `logs` folder. Press Ctrl+C to stop the bridge and gateway. The Wi-Fi IP, firewall rule, time provider, and hosts entry persist. Restore the Wi-Fi adapter’s previous IP settings before reusing that adapter on another network. [Windows WLAN commands](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/netsh-wlan) [Windows Time Service settings](https://learn.microsoft.com/en-us/windows-server/networking/windows-time-service/Windows-Time-Service-Tools-and-Settings)

Use spare boards with the actuators disconnected. These steps install standard bench firmware and replace both boards’ NVS settings. Preserve any provisioned boards and their original configuration.

1. Install Caddy with `winget install --id CaddyServer.Caddy --exact`. Open a fresh PowerShell window and check that `caddy version` runs. If using a downloaded executable, pass `-Caddy 'C:\path\to\caddy.exe'` to the launcher. Open the repository, update it, and install the Python tools. [WinGet install documentation](https://learn.microsoft.com/en-us/windows/package-manager/winget/install)

```powershell
git pull --ff-only
python -m pip install platformio esptool==4.5.1 esp-idf-nvs-partition-gen pyserial opencv-python face-recognition
```

2. Disable Windows random hardware addresses for `SmartHome-Net`. Run `Get-NetAdapter` to find the Wi-Fi adapter name. The example uses `Wi-Fi`. These commands generate matching board keys and install the private, ignored `.env` in the repository. The provisioning directory must be new.

```powershell
$Wifi = 'Wi-Fi'
$Private = Join-Path $env:LOCALAPPDATA 'SmartHome\wired-bench'
$GatewayMac = (Get-NetAdapter -Name $Wifi).MacAddress.Replace('-', ':')
python .\tools\provision_gate.py --wired --out $Private --gateway-sta $GatewayMac --ntp 192.168.4.2
python .\tools\configure_uart_env.py (Join-Path $Private 'credentials.json')
python -m esp_idf_nvs_partition_gen generate (Join-Path $Private 'hub.csv') hub-nvs.bin 0x5000 --outdir $Private
python -m esp_idf_nvs_partition_gen generate (Join-Path $Private 'uartcam.csv') camera-nvs.bin 0x5000 --outdir $Private
```

3. Use `python -m platformio device list` to identify both ports. Replace `COM7` and `COM8` below with the actual hub and camera ports. Use `cam_face_stream_s3_uart_led48` for the GPIO48 illumination model. Close any serial monitor and put the target board into ROM download mode if its programmer requires that. The standard bench profiles both place NVS at `0x9000`.

```powershell
$HubPort = 'COM7'
$CameraPort = 'COM8'
python -m platformio run -e esp32dev -t upload --upload-port $HubPort
python -m esptool --chip esp32 --port $HubPort write_flash --flash_mode keep --flash_size keep --flash_freq keep 0x9000 (Join-Path $Private 'hub-nvs.bin')
python -m platformio run -e cam_face_stream_s3_standalone_uart -t upload --upload-port $CameraPort
python -m esptool --chip esp32s3 --port $CameraPort write_flash --flash_mode keep --flash_size keep --flash_freq keep 0x9000 (Join-Path $Private 'camera-nvs.bin')
```

4. Reboot both boards normally. Open the private `credentials.json` locally and find the `wifi` and `operator` passwords. Join `SmartHome-Net` using the Wi-Fi password. In the adapter’s IPv4 settings, set IP address `192.168.4.2`, subnet mask `255.255.255.0`, and leave gateway and DNS blank. Check the hub with `Test-NetConnection 192.168.4.1 -Port 80`. Run a synchronized NTP server at `192.168.4.2` and allow UDP 123 from `192.168.4.1`. On Windows, enable **Computer Configuration → Administrative Templates → System → Windows Time Service → Time Providers → Enable Windows NTP Server** and restart the Windows Time service if using that provider. [Microsoft Windows Time Service settings](https://learn.microsoft.com/en-us/windows-server/networking/windows-time-service/Windows-Time-Service-Tools-and-Settings)
5. In a hosts-file editor running as administrator, add `127.0.0.1 smart-home.home.arpa` to `C:\Windows\System32\drivers\etc\hosts`. Start Caddy from the repository root. Allow it to install its local root CA, or import the root certificate shown in its startup log into the current user's trusted root store. [Caddy HTTPS and local trust](https://caddyserver.com/docs/automatic-https#local-https)

```powershell
caddy run --config Caddyfile.uart --adapter caddyfile --envfile .env
```

6. In a second PowerShell window at the repository root, start the bridge. Use the same camera port as above. Open `https://smart-home.home.arpa` and sign in as `operator` using the provisioned password. Confirm the preview works and the guest-pass form shows the hub clock is ready. Test entry decisions before reconnecting an actuator.

```powershell
python .\tools\laptop_face_bridge.py --uart-port COM8 --resolution qvga
```
