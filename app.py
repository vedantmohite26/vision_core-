from flask import Flask, render_template, Response, jsonify, request, send_file, session, redirect, url_for
import cv2
import time
import json
import os
import threading
from datetime import datetime, timedelta
import socket
import config
from logic.detector import RoomMonitor
from logic.report_generator import generate_daily_report
import logic.push_service as push_service

app = Flask(__name__)
app.secret_key = os.urandom(24) # Secure random key for session
monitor = RoomMonitor()

# ── Persistent Settings File ──
SETTINGS_FILE = os.path.join(os.path.dirname(__file__), 'settings.json')
_start_time = time.time()
_total_detections = 0

def load_settings():
    try:
        with open(SETTINGS_FILE, 'r') as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except:
        return {}

def check_auth():
    settings = load_settings()
    # If no PIN is configured, allow all access (useful for initial setup)
    if not settings.get('secret_pin'):
        return True
    return session.get('authenticated') == True

@app.before_request
def require_login():
    # Only allow access to login page and static files without authentication
    if request.endpoint in ['login', 'static']:
        return
        
    # App exemptions for raw data (mobile app fetches)
    if request.path.startswith('/api/') or request.path in ['/stats', '/status', '/energy_live', '/server_settings', '/video_feed']:
        return

    if not check_auth():
        # Check for PIN in query parameters for API style access or convenience
        config_pin = load_settings().get('secret_pin')
        if config_pin and request.args.get('pin') == config_pin:
            session['authenticated'] = True
            return
            
        return redirect(url_for('login', next=request.url))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        pin = request.form.get('pin')
        settings = load_settings()
        if pin == settings.get('secret_pin'):
            session['authenticated'] = True
            next_url = request.args.get('next') or url_for('home')
            return redirect(next_url)
        return render_template('login.html', error="Invalid PIN Code")
    return render_template('login.html')

# ── Thread-safe shared state ──
_camera_lock = threading.Lock()
_latest_frame = None
_camera_running = False
_TARGET_FPS = 30
_FRAME_INTERVAL = 1.0 / _TARGET_FPS

# ── Energy Savings Constants ──
_BULB_WATTAGE = 200          # Watts (typical room: 4-5 bulbs × 40W)
_ELECTRICITY_RATE = 8.0      # ₹ per kWh (Indian average)
_energy_lock = threading.Lock()
_waste_seconds_today = 0.0   # accumulated empty-with-light seconds today
_session_waste_seconds = 0.0 # accumulated since app start
_last_waste_check = time.time()
_savings_date = datetime.now().strftime('%Y-%m-%d')  # reset tracker at midnight

# ── Occupancy History (10 min = 600 data points at 1 sample/sec) ──
from collections import deque
_occupancy_history = deque(maxlen=600)
_occupancy_timestamps = deque(maxlen=600)

# ── Optional system telemetry ──
try:
    import psutil
    _HAS_PSUTIL = True
except ImportError:
    _HAS_PSUTIL = False


def _camera_thread():
    """Capture frames in background — never blocks anything."""
    global _latest_frame, _camera_running
    
    if isinstance(config.CAMERA_SOURCE, int):
        camera = cv2.VideoCapture(config.CAMERA_SOURCE, cv2.CAP_DSHOW)
    else:
        camera = cv2.VideoCapture(config.CAMERA_SOURCE)
        
    # FORCE lowest possible buffer and 640x480 resolution to eliminate delay
    camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    camera.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    camera.set(cv2.CAP_PROP_FPS, 30)
    
    _camera_running = camera.isOpened()
    print(f"[CAMERA] Opened: {_camera_running}, Target: 30fps (640x480 Optimized)")

    consecutive_fails = 0

    while _camera_running:
        success, frame = camera.read()
        if success:
            with _camera_lock:
                _latest_frame = frame
            consecutive_fails = 0
        else:
            consecutive_fails += 1
            if consecutive_fails > 100:
                # If it consistently fails, back off and try re-initializing
                print("[ERROR] Camera feed lost. Attempting to reconnect...")
                camera.release()
                time.sleep(3)
                if isinstance(config.CAMERA_SOURCE, int):
                    camera = cv2.VideoCapture(config.CAMERA_SOURCE, cv2.CAP_DSHOW)
                else:
                    camera = cv2.VideoCapture(config.CAMERA_SOURCE)
                    
                camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                camera.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                camera.set(cv2.CAP_PROP_FPS, 30)
                
                _camera_running = camera.isOpened()
                consecutive_fails = 0
            else:
                time.sleep(0.05) # Prevent MSMF terminal flood

    camera.release()


def _ai_thread():
    """Run AI detection asynchronously — doesn't block the video stream.
    The AI processes frames as fast as it can. The overlay data is stored
    in monitor._overlay_* and drawn by the stream thread independently."""
    global _total_detections
    while True:
        with _camera_lock:
            frame = _latest_frame.copy() if _latest_frame is not None else None
        if frame is None:
            time.sleep(0.01)
            continue

        # AI processes locally as fast as the system allows
        monitor.process_frame(frame)
        if monitor.person_count > 0:
            _total_detections += 1

        # ── Record occupancy sample ──
        now = time.time()
        _occupancy_history.append(monitor.person_count)
        _occupancy_timestamps.append(now)


# ── Energy Waste Tracker Thread ──
def _energy_tracker_thread():
    """Runs every second: if room is empty + lights on, accumulate waste time."""
    global _waste_seconds_today, _session_waste_seconds, _last_waste_check, _savings_date
    while True:
        time.sleep(1)
        now_ts = time.time()
        now_date = datetime.now().strftime('%Y-%m-%d')

        with _energy_lock:
            # Reset daily counter at midnight
            if now_date != _savings_date:
                _waste_seconds_today = 0.0
                _savings_date = now_date

            # If energy is being wasted (empty room + lights on)
            if monitor.is_energy_wasted:
                elapsed = now_ts - _last_waste_check
                _waste_seconds_today += elapsed
                _session_waste_seconds += elapsed

            _last_waste_check = now_ts


# ── Daily Report Scheduler ──
def _daily_report_scheduler():
    """Background thread: auto-generate PDF report at 23:55 each day."""
    while True:
        now = datetime.now()
        # Next trigger at 23:55 today (or tomorrow if already past)
        target = now.replace(hour=23, minute=55, second=0, microsecond=0)
        if now >= target:
            target += timedelta(days=1)
        wait_seconds = (target - now).total_seconds()
        print(f"[REPORT SCHEDULER] Next daily report in {wait_seconds/3600:.1f}h at {target.strftime('%H:%M')}")
        time.sleep(wait_seconds)

        # Generate report for today
        try:
            today = datetime.now().strftime('%Y-%m-%d')
            filepath = generate_daily_report(target_date=today, room_name=config.ROOM_NAME)
            print(f"[REPORT SCHEDULER] Auto-generated: {filepath}")
        except Exception as e:
            print(f"[REPORT SCHEDULER] Failed: {e}")


# Start threads
_cam_thread = threading.Thread(target=_camera_thread, daemon=True)
_cam_thread.start()
_ai_thread_obj = threading.Thread(target=_ai_thread, daemon=True)
_ai_thread_obj.start()
_energy_tracker = threading.Thread(target=_energy_tracker_thread, daemon=True)
_energy_tracker.start()
_report_thread = threading.Thread(target=_daily_report_scheduler, daemon=True)
_report_thread.start()
time.sleep(0.5)


def apply_saved_settings():
    """Load settings from JSON file and apply to config module."""
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, 'r') as f:
                saved = json.load(f)
            if 'receiver_email' in saved:
                config.RECEIVER_EMAIL = saved['receiver_email']
            if 'room_name' in saved:
                config.ROOM_NAME = saved['room_name']
            if 'whatsapp_receiver' in saved:
                config.WHATSAPP_RECEIVER_NUMBER = saved['whatsapp_receiver']
            if 'alert_delay' in saved:
                config.ALERT_DELAY_SECONDS = int(saved['alert_delay'])
            print(f"[SETTINGS] Loaded from {SETTINGS_FILE}")
            print(f"  → Receiver: {config.RECEIVER_EMAIL}")
            print(f"  → WhatsApp: {getattr(config, 'WHATSAPP_RECEIVER_NUMBER', 'None')}")
            print(f"  → Room: {config.ROOM_NAME}")
            print(f"  → Alert Delay: {config.ALERT_DELAY_SECONDS}s")
        except Exception as e:
            print(f"[SETTINGS] Failed to load: {e}")


def save_settings():
    """Save current config settings to JSON file."""
    data = {
        'receiver_email': config.RECEIVER_EMAIL,
        'room_name': config.ROOM_NAME,
        'alert_delay': config.ALERT_DELAY_SECONDS,
        'whatsapp_receiver': getattr(config, 'WHATSAPP_RECEIVER_NUMBER', '')
    }
    try:
        with open(SETTINGS_FILE, 'w') as f:
            json.dump(data, f, indent=2)
        return True
    except Exception as e:
        print(f"[SETTINGS] Failed to save: {e}")
        return False


# Load saved settings on startup
apply_saved_settings()


def generate_frames():
    """Stream at 30fps.
    
    KEY ARCHITECTURE: We always grab the LATEST raw camera frame,
    overlay the latest AI boxes onto it, and stream it.
    The AI thread updates overlay data independently.
    This means the video is always smooth even if AI is slow.
    """
    while True:
        with _camera_lock:
            frame = _latest_frame.copy() if _latest_frame is not None else None

        if frame is None:
            time.sleep(0.01)
            continue

        # Draw latest AI detections onto the raw frame
        display = monitor.draw_overlay(frame)

        # Compress JPEG slightly more to drastically reduce network delay over Cloudflare/Wi-Fi
        ret, buffer = cv2.imencode('.jpg', display, [cv2.IMWRITE_JPEG_QUALITY, 60])
        frame_bytes = buffer.tobytes()
        yield (b'--frame\r\n'
               b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')

        time.sleep(_FRAME_INTERVAL)


# ── Page Routes ──

@app.route('/')
def home():
    """Project landing page."""
    return render_template('home.html')

@app.route('/monitor')
def monitor_page():
    return render_template('monitor.html')

@app.route('/sw.js')
def serve_sw():
    return send_file(os.path.join('static', 'sw.js'), mimetype='application/javascript')


@app.route('/history')
def history_page():
    return render_template('history.html')


@app.route('/reports')
def reports_page():
    return render_template('reports.html')


@app.route('/settings')
def settings_page():
    return render_template('settings.html')

@app.route('/video_feed')
def video_feed():
    return Response(generate_frames(), mimetype='multipart/x-mixed-replace; boundary=frame')


# ── API Routes ──

@app.route('/status')
def status():
    return jsonify({
        "person_count": monitor.person_count,
        "light_status": monitor.light_status,
        "is_energy_wasted": monitor.is_energy_wasted,
        "time_since_presence": int(time.time() - monitor.last_seen_time),
        "ai_fps": monitor._ai_fps
    })

@app.route('/api/settings', methods=['GET'])
def get_settings():
    """Return current settings."""
    return jsonify({
        "receiver_email": config.RECEIVER_EMAIL,
        "room_name": config.ROOM_NAME,
        "alert_delay": config.ALERT_DELAY_SECONDS,
        "whatsapp_receiver": getattr(config, 'WHATSAPP_RECEIVER_NUMBER', '')
    })

@app.route('/api/settings', methods=['POST'])
def update_settings():
    """Update settings and persist to disk."""
    data = request.get_json()
    if not data:
        return jsonify({"error": "No data provided"}), 400

    if 'receiver_email' in data:
        email = data['receiver_email'].strip()
        if '@' not in email or '.' not in email:
            return jsonify({"error": "Invalid email address"}), 400
        config.RECEIVER_EMAIL = email

    if 'room_name' in data:
        config.ROOM_NAME = data['room_name'].strip()
        
    if 'whatsapp_receiver' in data:
        config.WHATSAPP_RECEIVER_NUMBER = data['whatsapp_receiver'].strip()

    if 'alert_delay' in data:
        try:
            config.ALERT_DELAY_SECONDS = int(data['alert_delay'])
        except ValueError:
            pass

    monitor.alert_sent = False
    print(f"[SETTINGS] Updated → Email: {config.RECEIVER_EMAIL}, Room: {config.ROOM_NAME}, Delay: {config.ALERT_DELAY_SECONDS}s")

    saved = save_settings()

    return jsonify({
        "success": True,
        "saved_to_disk": saved,
        "receiver_email": config.RECEIVER_EMAIL,
        "room_name": config.ROOM_NAME,
        "alert_delay": config.ALERT_DELAY_SECONDS,
        "whatsapp_receiver": getattr(config, 'WHATSAPP_RECEIVER_NUMBER', '')
    })


@app.route('/api/test_email', methods=['POST'])
def test_email():
    """Send a test email to verify the receiver address works."""
    success, message = monitor.send_test_email()
    return jsonify({
        "success": success,
        "message": message,
        "receiver_email": config.RECEIVER_EMAIL
    })


@app.route('/api/history')
def history():
    """Return energy audit log entries."""
    log_file = os.path.join(os.path.dirname(__file__), 'reports', 'energy_audit.csv')
    entries = []
    if os.path.exists(log_file):
        try:
            import csv
            with open(log_file, 'r') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    entries.append(row)
            entries = entries[-50:]
        except Exception:
            pass
    return jsonify({"entries": entries, "total": len(entries)})

@app.route('/api/vapid_public_key')
def vapid_public_key():
    return jsonify({"public_key": push_service.get_public_key()})

@app.route('/api/subscribe', methods=['POST'])
def subscribe():
    sub_info = request.get_json()
    if not sub_info:
        return jsonify({"success": False}), 400
        
    added = push_service.add_subscription(sub_info)
    if added:
        return jsonify({"success": True, "message": "Subscribed for push notifications."})
    else:
        return jsonify({"success": True, "message": "Already subscribed"})


@app.route('/stats')
def stats():
    """Return system runtime stats with hardware info and system telemetry."""
    uptime = int(time.time() - _start_time)
    hours, remainder = divmod(uptime, 3600)
    minutes, seconds = divmod(remainder, 60)

    result = {
        "uptime": f"{hours}h {minutes}m {seconds}s",
        "uptime_seconds": uptime,
        "total_frames_with_humans": _total_detections,
        "current_person_count": monitor.person_count,
        "alerts_sent": monitor.alert_sent,
        "ai_fps": monitor._ai_fps,
        "hardware": monitor.hw_info,
        "engine": "YOLOv8n (Tracker) + YOLOv8m (Verifier)"
    }

    # ── System telemetry (if psutil available) ──
    if _HAS_PSUTIL:
        try:
            result["system"] = {
                "cpu_percent": psutil.cpu_percent(interval=0),
                "ram_percent": psutil.virtual_memory().percent,
                "ram_used_gb": round(psutil.virtual_memory().used / 1e9, 1),
                "ram_total_gb": round(psutil.virtual_memory().total / 1e9, 1),
            }
        except Exception:
            pass

    return jsonify(result)

@app.route('/api/energy_savings')
def energy_savings():
    """Return historical energy savings data from audit CSV."""
    import csv
    from collections import defaultdict

    log_file = os.path.join(os.path.dirname(__file__), 'reports', 'energy_audit.csv')
    daily_waste = defaultdict(float)  # date → total waste seconds

    if os.path.exists(log_file):
        try:
            with open(log_file, 'r') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    ts = row.get('Timestamp', '')
                    dur = float(row.get('Duration_Seconds', 0))
                    day = ts[:10] if len(ts) >= 10 else 'Unknown'
                    daily_waste[day] += dur
        except Exception:
            pass

    # Last 7 days
    labels = []
    data = []
    for i in range(6, -1, -1):
        d = (datetime.now() - timedelta(days=i)).strftime('%Y-%m-%d')
        labels.append((datetime.now() - timedelta(days=i)).strftime('%a'))
        waste_hrs = round(daily_waste.get(d, 0) / 3600, 2)
        data.append(waste_hrs)

    return jsonify({"labels": labels, "data": data})


@app.route('/api/history_stats')
def history_stats():
    """Return aggregated statistics for the History Dashboard."""
    import csv
    from collections import defaultdict
    log_file = os.path.join(os.path.dirname(__file__), 'reports', 'energy_audit.csv')
    
    total_seconds = 0.0
    incident_count = 0
    daily_totals = defaultdict(float)
    
    if os.path.exists(log_file):
        try:
            with open(log_file, 'r') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    dur = float(row.get('Duration_Seconds', 0))
                    total_seconds += dur
                    incident_count += 1
                    ts = row.get('Timestamp', '')
                    day = ts[:10] if len(ts) >= 10 else 'Unknown'
                    daily_totals[day] += dur
        except Exception:
            pass
            
    total_hours = total_seconds / 3600
    kwh_wasted = total_hours * (_BULB_WATTAGE / 1000)
    money_wasted = kwh_wasted * _ELECTRICITY_RATE
    
    # Estimate "Money Saved" based on system uptime vs waste
    uptime_hours = (time.time() - _start_time) / 3600
    potential_cost = uptime_hours * (_BULB_WATTAGE / 1000) * _ELECTRICITY_RATE
    money_saved = max(0, potential_cost - money_wasted)

    return jsonify({
        "total_incidents": incident_count,
        "total_waste_hours": round(total_hours, 2),
        "total_money_wasted": round(money_wasted, 2),
        "total_money_saved": round(money_saved, 2),
        "avg_incident_duration": round(total_seconds / incident_count, 1) if incident_count > 0 else 0
    })


@app.route('/api/energy_live')
def energy_live():
    """Real-time energy savings estimator — ₹ and kWh saved today."""
    with _energy_lock:
        waste_today = _waste_seconds_today
        waste_session = _session_waste_seconds

    waste_hours_today = waste_today / 3600
    waste_hours_session = waste_session / 3600

    # Energy = Power × Time; Cost = Energy × Rate
    kwh_today = waste_hours_today * (_BULB_WATTAGE / 1000)
    money_today = kwh_today * _ELECTRICITY_RATE
    kwh_session = waste_hours_session * (_BULB_WATTAGE / 1000)
    money_session = kwh_session * _ELECTRICITY_RATE

    # Current waste rate (₹/hour if lights are on empty now)
    rate_per_hour = (_BULB_WATTAGE / 1000) * _ELECTRICITY_RATE

    return jsonify({
        "today": {
            "waste_seconds": round(waste_today, 1),
            "waste_minutes": round(waste_today / 60, 1),
            "kwh_wasted": round(kwh_today, 3),
            "money_wasted": round(money_today, 2),
        },
        "session": {
            "waste_seconds": round(waste_session, 1),
            "kwh_wasted": round(kwh_session, 3),
            "money_wasted": round(money_session, 2),
        },
        "config": {
            "bulb_wattage": _BULB_WATTAGE,
            "electricity_rate": _ELECTRICITY_RATE,
            "rate_per_hour": round(rate_per_hour, 2),
        },
        "is_wasting_now": monitor.is_energy_wasted
    })


@app.route('/api/occupancy_history')
def occupancy_history():
    """Return last 10 minutes of person_count samples for live chart."""
    # Downsample to ~1 point per 5 seconds for smooth chart (max 120 points)
    counts = list(_occupancy_history)
    timestamps = list(_occupancy_timestamps)

    if len(counts) == 0:
        return jsonify({"labels": [], "data": []})

    # Downsample: take every 5th sample
    step = max(1, len(counts) // 120)
    sampled_counts = counts[::step]
    sampled_times = timestamps[::step]

    now = time.time()
    labels = []
    for t in sampled_times:
        ago = int(now - t)
        if ago < 60:
            labels.append(f"{ago}s ago")
        else:
            labels.append(f"{ago // 60}m {ago % 60}s")

    return jsonify({
        "labels": labels,
        "data": sampled_counts,
        "current": monitor.person_count
    })


@app.route('/api/generate_report', methods=['POST'])
def generate_report():
    """Generate a PDF report on-demand and return download info."""
    data = request.get_json() or {}
    target_date = data.get('date', datetime.now().strftime('%Y-%m-%d'))
    room = data.get('room_name', config.ROOM_NAME)

    try:
        filepath = generate_daily_report(target_date=target_date, room_name=room)
        filename = os.path.basename(filepath)
        return jsonify({
            "success": True,
            "message": f"Report generated for {target_date}",
            "filename": filename,
            "download_url": f"/download_report/{filename}"
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


@app.route('/download_report/<filename>')
def download_report(filename):
    """Download a generated PDF report."""
    reports_dir = os.path.join(os.path.dirname(__file__), 'reports')
    filepath = os.path.join(reports_dir, filename)
    if not os.path.exists(filepath) or not filename.endswith('.pdf'):
        return jsonify({"error": "Report not found"}), 404
    return send_file(filepath, as_attachment=True, download_name=filename)


@app.route('/api/reports')
def list_reports():
    """List all available PDF reports."""
    reports_dir = os.path.join(os.path.dirname(__file__), 'reports')
    reports = []
    if os.path.isdir(reports_dir):
        for f in sorted(os.listdir(reports_dir), reverse=True):
            if f.endswith('.pdf'):
                fpath = os.path.join(reports_dir, f)
                reports.append({
                    "filename": f,
                    "download_url": f"/download_report/{f}",
                    "size_kb": round(os.path.getsize(fpath) / 1024, 1),
                    "created": datetime.fromtimestamp(
                        os.path.getmtime(fpath)).strftime('%Y-%m-%d %H:%M')
                })
    return jsonify({"reports": reports})
def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

if __name__ == '__main__':
    local_ip = get_local_ip()
    
    def start_tunnel():
        import subprocess, re, time
        time.sleep(2)  # Give Flask a moment to start
        print(f"\n[TUNNEL] Requesting fast Cloudflare routing...")
        startupinfo = None
        if os.name == 'nt':
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            
        process = subprocess.Popen(
            'npx -y cloudflared tunnel --url http://localhost:5000',
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            startupinfo=startupinfo,
            shell=True
        )
        for line in process.stderr:
            match = re.search(r'(https://[a-zA-Z0-9-]+\.trycloudflare\.com)', line)
            if match:
                url = match.group(1)
                print("\n" + "=" * 60)
                print("🚀 VISIONCORE MOBILE APP SETUP — FAST CLOUDFLARE URL")
                print("=" * 60)
                print("Type this exact URL into the Settings tab on your mobile app:\n")
                print(f"      {url}")
                print("\n(This is a fast tunnel that generates fresh securely every time)")
                print("=" * 60 + "\n")
                break
                
    import threading
    threading.Thread(target=start_tunnel, daemon=True).start()

    print("\n" + "=" * 60)
    print("📱 VISIONCORE MOBILE APP SETUP — LOCAL WIFI URL")
    print("=" * 60)
    print("For Local WiFi only:\n")
    print(f"      http://{local_ip}:5000")
    print("=" * 60 + "\n")
    app.run(host='0.0.0.0', port=5000, debug=True, use_reloader=False)
