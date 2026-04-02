# 🔦 VisionCore — AI-Powered Smart Room Energy Monitor

VisionCore is an intelligent energy monitoring system that uses AI-powered computer vision to detect room occupancy and alert when lights are left on in empty rooms — saving electricity and reducing waste.

## ✨ Features

- **Real-time Person Detection** — YOLOv8-based object detection with anti-spoof (poster/phone screen filtering)
- **Light Status Analysis** — Classifies room lighting as ON/OFF using brightness analysis
- **Energy Waste Alerts** — Sends email, WhatsApp & push notifications when lights are on in empty rooms
- **Live Dashboard** — Web-based monitoring with live video feed, occupancy charts & energy stats
- **Mobile App** — Flutter companion app for remote monitoring via local WiFi or Cloudflare tunnel
- **Daily PDF Reports** — Auto-generated energy audit reports with charts and savings estimates
- **Liveness Detection** — Anti-spoof system to ignore posters, photos & phone screens as real humans

## 📋 Prerequisites

- Python 3.9+
- Flutter SDK (for mobile app)
- Webcam or RTSP camera source
- Gmail account with [App Password](https://myaccount.google.com/apppasswords) (for email alerts)

## 🚀 Quick Start

### 1. Clone the Repository

```bash
git clone https://github.com/YOUR_USERNAME/VisionCore.git
cd VisionCore
```

### 2. Install Python Dependencies

```bash
pip install flask opencv-python ultralytics pywebpush pywhatkit pyautogui psutil fpdf matplotlib mediapipe
```

### 3. Download YOLO Model Weights

Download these files and place them in the project root:

| File | Source |
|------|--------|
| `yolov8n.pt` | [Ultralytics YOLOv8n](https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt) |
| `yolov8s.pt` | [Ultralytics YOLOv8s](https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8s.pt) |
| `yolov8m.pt` | [Ultralytics YOLOv8m](https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8m.pt) |
| `MiniFASNetV2.pth` | [Silent Face Anti-Spoofing](https://github.com/minivision-ai/Silent-Face-Anti-Spoofing) |
| `face_landmarker.task` | [MediaPipe Face Landmarker](https://developers.google.com/mediapipe/solutions/vision/face_landmarker#models) |

### 4. Configure Credentials

```bash
# Copy example configs and fill in your values
cp config.example.py config.py
cp settings.example.json settings.json
cp vapid_keys.example.json vapid_keys.json
```

Then edit `config.py` with your email, app password, and phone number.

### 5. Generate VAPID Keys (for Push Notifications)

```python
# Run in Python to generate your own VAPID keys
from pywebpush import webpush
import json
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization
import base64

# Generate a new ECDSA key pair
private_key = ec.generate_private_key(ec.SECP256R1())
public_key = private_key.public_key()

# Export
priv_pem = private_key.private_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PrivateFormat.PKCS8,
    encryption_algorithm=serialization.NoEncryption()
).decode()

pub_numbers = public_key.public_numbers()
x = pub_numbers.x.to_bytes(32, 'big')
y = pub_numbers.y.to_bytes(32, 'big')
pub_b64 = base64.urlsafe_b64encode(b'\x04' + x + y).rstrip(b'=').decode()

keys = {"public_key": pub_b64, "private_key_pem": priv_pem}
with open("vapid_keys.json", "w") as f:
    json.dump(keys, f, indent=2)

print("VAPID keys generated and saved to vapid_keys.json")
```

### 6. Run the Server

```bash
python app.py
```

The server starts at `http://localhost:5000` with a Cloudflare tunnel URL printed in the console.

## 📱 Mobile App Setup

1. Open `mobile_app/` in your IDE
2. Run `flutter pub get`
3. Build: `flutter run`
4. In the app's Settings tab, enter your server URL (local IP or Cloudflare tunnel)

## 📁 Project Structure

```
VisionCore/
├── app.py                  # Flask server — routes, video stream, APIs
├── config.py               # ⚠️ YOUR credentials (gitignored)
├── config.example.py       # Template for config.py
├── logic/
│   ├── detector.py         # YOLOv8 room monitor + alert system
│   ├── liveness.py         # Anti-spoof detection
│   ├── push_service.py     # Web push notifications
│   └── report_generator.py # PDF report generation
├── templates/              # HTML pages (home, monitor, settings, etc.)
├── static/                 # CSS, JS, service worker
├── reports/                # Auto-generated PDF reports
├── mobile_app/             # Flutter companion app
│   ├── lib/
│   │   ├── screens/        # App screens
│   │   ├── services/       # API service
│   │   └── widgets/        # MJPEG viewer, etc.
│   └── pubspec.yaml
└── README.md
```

## ⚙️ Configuration

All settings are in `config.py`:

| Setting | Description | Default |
|---------|-------------|---------|
| `CAMERA_SOURCE` | Webcam index or RTSP URL | `0` |
| `ALERT_DELAY_SECONDS` | Seconds empty before alert | `30` |
| `BRIGHTNESS_THRESHOLD` | Below this = dark room | `40` |
| `NIGHT_START_HOUR` / `NIGHT_END_HOUR` | Night time range | `19` / `6` |
| `SENDER_EMAIL` | Gmail address for sending alerts | — |
| `SENDER_PASSWORD` | Gmail App Password | — |
| `RECEIVER_EMAIL` | Email to receive alerts | — |
| `WHATSAPP_RECEIVER_NUMBER` | WhatsApp number for alerts | — |

## 📄 License

This project is open source. See [LICENSE](LICENSE) for details.
