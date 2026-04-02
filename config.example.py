# config.py - Monitoring Settings
# ─────────────────────────────────────────────────────
# SETUP: Copy this file to `config.py` and fill in your values.
#        cp config.example.py config.py
# ─────────────────────────────────────────────────────

ROOM_NAME = "Lab 1"
CAMERA_SOURCE = 0  # Use 0 for Webcam, or "rtsp://..." for CCTV
ALERT_DELAY_SECONDS = 30  # Time empty before alert

# Light Classification
BRIGHTNESS_THRESHOLD = 40  # Below this = Dark
WINDOW_ZONE = [0.0, 0.0, 0.45, 0.65]  # [x_start, y_start, x_end, y_end] as %

# Night detection
NIGHT_START_HOUR = 19  # 7 PM
NIGHT_END_HOUR = 6     # 6 AM

# --- EMAIL ALERT SYSTEM ---
# Generate a Gmail App Password: https://myaccount.google.com/apppasswords
SENDER_EMAIL = "your-email@gmail.com"
SENDER_PASSWORD = "xxxx xxxx xxxx xxxx"   # Gmail App Password (NOT your real password)
RECEIVER_EMAIL = "receiver@example.com"

# --- WHATSAPP ALERT SYSTEM ---
WHATSAPP_RECEIVER_NUMBER = "+1234567890"
