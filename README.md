# Smart Home Automation, Vision & Safety System

The ESP32-S3 camera sends JPEGs over USB-UART to the laptop bridge. The bridge validates the camera frames, checks face liveness, and decodes guest QR codes. The ESP32 hub authorizes door and RFID gate access. Caddy provides the HTTPS dashboard and authorized camera snapshots.

## System architecture

1. **Main Hub (`[env:esp32dev]`, [`src/main.cpp`](src/main.cpp))**
   - **Safety Sensors**: Digital Flame IR (`DO` → `GPIO34`), Analog Smoke/Gas MQ-2 (`AO` → `GPIO35`, 2,500 mV default), PIR Motion (`GPIO27`), and HC-SR04 Ultrasonic (`TRIG=GPIO32`, `ECHO=GPIO33`, `<= 25.0 cm`) → sweeping **Siren Buzzer (`GPIO25`)**.
   - **Per-Sensor Alarm Bypass / Ignore**: Dedicated 1-click toggles and NVS settings allow bypassing/muting the siren trigger for individual sensors (e.g. ignore MQ-2 or Flame sensor alarm) while keeping real-time visual telemetry active and other alarms fully armed.
   - **PIR Scheduled Night Guard**: Restricts the loud siren activation on motion to the overnight window between **Midnight (00:00) and 7:00 AM (07:00)**; movement during the day displays in the UI but remains silent.
   - **Smart Lighting Controller (`GPIO21`)**: 3.3V digital output driving a relay module or MOSFET circuit with dashboard controls, automated event logging, and voice feedback.
   - **HW-104 Spoken Voice Speaker (`GPIO4`)**: PAM8403 2×3W Class-D audio amplifier driven via 312.5 kHz LEDC PWM carrier (4× oversampled) with non-blocking FreeRTOS streaming, providing **100% offline natural human spoken sentences** for completed actions (*"Light turned on/off"*, *"Door unlocked/locked"*, *"Car gate opened/closed"*, *"Access granted, welcome home"*, *"Access denied"*, *"Warning: smoke/flame detected"*, and *"Command confirmed"*), with an NVS toggle between natural speech and musical chimes.
   - **INMP441 I2S Digital Microphone (`GPIO17`, `GPIO16`, `GPIO23`)**: Hardware I2S Master RX sampling at 16 kHz, real-time RMS audio level meter, Voice Activity Detection (VAD), and extensible voice command dispatcher.
   - **MFRC522 RFID Card Access**: Hardware SPI reader (`SS=GPIO5`, `RST=GPIO22`, `SCK=GPIO14`, `MOSI=GPIO13`, `MISO=GPIO12`) opening the dual car gate on authorized UID `52411902`.
   - **Car Gate Servos (`GPIO18`, `GPIO19`)**: `0° ↔ 160°` smooth non-blocking PWM ramp, opened (`5 seconds`) when an authorized RFID card is presented.
   - **3rd Face Door Servo (`GPIO26`)**: `0° ↔ 160°` smooth non-blocking PWM ramp, opened for its configured hold time by a valid face check, guest QR pass, or authorized operator.
   - **Intruder Siren Pulse**: Triggers a **`4-second`** siren burst (`GPIO25` + `GPIO4`) whenever Camera 1 reports an unrecognized face or an unauthorized RFID card is scanned.
   - **Wireless Hub & Web Admin Panel**: Hosts Wi-Fi SoftAP **`SmartHome-Net`** (private provisioned password, default channel `1`, device-side IP `192.168.4.1`) + optional Home Wi-Fi STA uplink, and a **Full Web Admin Dashboard**:
     - **Live System Clock & Time Sync**: Displays live clock (default boot time: 12:00 PM), 1-click Browser Time Sync, and manual time setter.
     - **Smart Lighting Switch**: Interactive ON/OFF/Toggle dashboard buttons with live state feedback on `GPIO21`.
     - **Voice Assistant & VU Meter**: Real-time microphone VU level bar, speech activity indicator badge, speaker status, and instant voice verification test triggers.
     - **Live Camera Streams**: Authorized snapshots from the wired laptop bridge in the hub dashboard.
     - **Sensors & Telemetry**: Dynamic visual gauges and alert badges for Flame (`AO`), Smoke (`MQ-2`), Motion (`PIR`), and Ultrasonic (`HC-SR04`).
     - **Manual Overrides**: Quick-action controls for Car Gate (open/close), Face Door (unlock/lock), Smart Light (toggle), and Siren Alarm (mute/test).
     - **NVS Settings & Event Log**: Save custom thresholds, PIR schedule hours, timers, and Home Wi-Fi credentials to Flash, and view the live rolling system event log.

2. **Wired face camera** ([`src/cam_usb_stream/main.cpp`](src/cam_usb_stream/main.cpp)) sends authenticated frames over a 3.3 V USB-UART adapter such as a CH340.
3. **Laptop bridge** ([`tools/laptop_uart_face_bridge.py`](tools/laptop_uart_face_bridge.py)) serves the local preview and sends authenticated decisions to the hub.

## Wiring

### Main ESP32 Hub (`esp32dev`)

| Component | Module Pin | ESP32 GPIO | Mode | Notes |
| --- | --- | --- | --- | --- |
| **Smart Light (Relay / MOSFET)** | `IN / Gate` | `GPIO21` | Digital Output (`3.3 V`) | Connect to 5V relay module IN or MOSFET gate to switch light loads |
| **HW-104 Spoken Voice Speaker** | `L / R` (Audio In) | `GPIO4` | LEDC 312.5 kHz PWM (8-bit, Timer 3 Ch 6) | PAM8403 2×3W Class-D amplifier; non-blocking FreeRTOS natural spoken sentences & dual siren alarms |
| **INMP441 I2S Microphone** | `SCK` (BCLK)<br>`WS` (LRCLK)<br>`SD` (Data)<br>`L/R` (Channel)<br>`VDD` | `GPIO17`<br>`GPIO16`<br>`GPIO23`<br>`GND`<br>`3V3` | Hardware I2S (`I2S_NUM_0`) | 16 kHz Master RX digital microphone; VDD connects strictly to 3.3V (NOT 5V) |
| **Flame Sensor** | `DO` | `GPIO34` | Digital Input (`INPUT`) | Active-LOW (0V = Flame, 3.3V = Safe); potentiometer calibrated on module; siren trigger can be ignored via dashboard |
| **MQ-2 Smoke Sensor** | `AO` | `GPIO35` | Analog input (`ADC1`) | Default alarm threshold is 2,500 mV. Match the signal voltage to the ESP32 input limits. |
| **PIR Motion Sensor** | `OUT` | `GPIO27` | `INPUT_PULLDOWN` | Active `HIGH` (`3.3 V` logic); siren only activates during night window (**Midnight–7 AM**) |
| **Ultrasonic Sensor** | `TRIG` | `GPIO32` | Digital Output | 10 µs trigger pulse every `60 ms` (`<= 25.0 cm` triggers siren) |
| **Ultrasonic Sensor** | `ECHO` | `GPIO33` | Digital Input | **Use 5 V → 3.3 V voltage divider** |
| **Buzzer** | `SIG` / `+` | `GPIO25` | LEDC Tone PWM (8-bit, Timer 2 Ch 4) | `700 Hz ↔ 1800 Hz` alarm siren |
| **Car Gate Servo 1** | `PWM` | `GPIO18` | `ESP32Servo` 50 Hz (16-bit, Timer 0) | Opens `0° → 160°` (`5 s`) on valid RFID UID `52411902` |
| **Car Gate Servo 2** | `PWM` | `GPIO19` | `ESP32Servo` 50 Hz (16-bit, Timer 0) | Opens `0° → 160°` (`5 s`) on valid RFID UID `52411902` |
| **Face Door Servo 3** | `PWM` | `GPIO26` | `ESP32Servo` 50 Hz (16-bit, Timer 0) | Opens `0° → 160°` (`3 s`) on recognized face from Camera 1 |
| **MFRC522 RFID Reader** | `SDA` / `SS`<br>`SCK`<br>`MOSI`<br>`MISO`<br>`RST` | `GPIO5`<br>`GPIO14`<br>`GPIO13`<br>`GPIO12`<br>`GPIO22` | Hardware SPI (`MFRC522`) | Reads 13.56 MHz RFID tags; accepted UID: `52411902` |

## Build and deploy

| PlatformIO profile | Hardware |
| --- | --- |
| `esp32dev` | Main ESP32 hub |
| `cam_face_stream_s3_standalone_uart` | Wired ESP32-S3 camera |
| `cam_face_stream_s3_uart_led48` | Wired ESP32-S3 camera with illumination on GPIO48 |

Run `pio run` to build all three profiles. Follow the [UART deployment guide](UART_DEPLOYMENT.md) for provisioning, the gateway, and the laptop bridge. See the [security deployment guide](SECURITY_DEPLOYMENT.md) for closing and testing the gate safely and for the signed hub build.
