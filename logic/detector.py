import cv2
import numpy as np
import time
import threading
from datetime import datetime
from ultralytics import YOLO
import sys
import os
import smtplib
from email.mime.text import MIMEText
import torch
from collections import deque
import pywhatkit
from logic import push_service
from logic.liveness import LivenessDetector

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import config
except ImportError:
    from .. import config


def _compute_iou(boxA, boxB):
    """Compute Intersection over Union between two boxes [x1,y1,x2,y2]."""
    xA = max(boxA[0], boxB[0])
    yA = max(boxA[1], boxB[1])
    xB = min(boxA[2], boxB[2])
    yB = min(boxA[3], boxB[3])
    inter = max(0, xB - xA) * max(0, yB - yA)
    if inter == 0:
        return 0.0
    areaA = (boxA[2] - boxA[0]) * (boxA[3] - boxA[1])
    areaB = (boxB[2] - boxB[0]) * (boxB[3] - boxB[1])
    return inter / (areaA + areaB - inter)


def _is_inside_screen(person_box, screen_box, is_phone=False):
    """
    Scale-Aware containment check.
    A person is 'on a screen' ONLY if their box is significantly contained 
    within the screen AND they are not much larger than the screen area.
    """
    xA = max(person_box[0], screen_box[0])
    yA = max(person_box[1], screen_box[1])
    xB = min(person_box[2], screen_box[2])
    yB = min(person_box[3], screen_box[3])
    
    inter = max(0, xB - xA) * max(0, yB - yA)
    if inter == 0:
        return False
        
    area_person = (person_box[2] - person_box[0]) * (person_box[3] - person_box[1])
    area_screen = (screen_box[2] - screen_box[0]) * (screen_box[3] - screen_box[1])
    
    if area_person == 0 or area_screen == 0:
        return False

    # ── RULE 1: Reality Check ──
    # If the detected 'person' is physically LARGER than the screen, 
    # it's usually a real human in front of or behind the device.
    if area_person > (area_screen * 1.2):
        return False

    # ── RULE 2: Class-Aware Thresholds ──
    overlap_ratio = inter / area_person
    
    if is_phone:
        # Cell phones are held close, so overlap is very high for spoofs.
        # But a hand holding a phone might still overlap 60% of a face.
        return overlap_ratio > 0.70
    else:
        # For Monitors/TVs, a spoofed headshot is almost ALWAYS 
        # completely enclosed by the screen. Use a very strict 85%.
        return overlap_ratio > 0.85


class RoomMonitor:
    def __init__(self):
        print("[INIT] ═══════════════════════════════════════")
        print("[INIT] Loading Optimized Detection Pipeline...")

        # ── Auto-detect GPU/CPU ──
        self._device = 'cuda' if torch.cuda.is_available() else 'cpu'
        self._use_half = torch.cuda.is_available()
        gpu_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'N/A'
        vram = f"{torch.cuda.get_device_properties(0).total_mem / 1e9:.1f} GB" if torch.cuda.is_available() else 'N/A'

        print(f"[INIT] Device: {self._device.upper()}")
        if torch.cuda.is_available():
            print(f"[INIT] GPU: {gpu_name} ({vram} VRAM)")
            print(f"[INIT] FP16 Half-Precision: ENABLED")
        else:
            print(f"[INIT] No CUDA GPU — using CPU")
            print(f"[INIT] TIP: Install CUDA toolkit + torch-cuda for 5-10x speedup")

        # ── Primary: YOLOv8s (small) + tracking — balanced for accuracy and speed ──
        self.model_primary = YOLO('yolov8s.pt')
        # ── Secondary: YOLOv8m — runs in background for verification ──
        self.model_secondary = YOLO('yolov8m.pt')

        if self._device == 'cuda':
            self.model_primary.to(self._device)
            self.model_secondary.to(self._device)
            dummy = np.zeros((320, 320, 3), dtype=np.uint8)
            self.model_primary(dummy, verbose=False)
            self.model_secondary(dummy, verbose=False)
            print("[INIT] GPU Warmup Complete ✓")

        self.model_names = self.model_primary.names
        print("[INIT] Pipeline: YOLOv8s (Tracker) + YOLOv8m (Verifier)")
        print("[INIT] ═══════════════════════════════════════")

        # ── State ──
        self.person_count = 0
        self.last_seen_time = time.time()
        self.light_status = "Dark"
        self.is_energy_wasted = False
        self.alert_sent = False

        # ── Inference settings ──
        self._infer_size = (320, 320) if self._device == 'cuda' else (256, 256)

        # ── Performance tracking ──
        self._ai_fps = 0.0
        self._fps_ring = deque(maxlen=30)

        # ── Temporal smoothing for stable count ──
        self._count_history = deque(maxlen=10)
        self._human_track_history = {}  # track_id -> deque of (cx, cy, w, h)

        # ── Overlay data (shared with stream thread) ──
        self._overlay_lock = threading.Lock()
        self._overlay_humans = []       # [(x1,y1,x2,y2,conf,track_id), ...]
        self._overlay_objects = []      # [{'coords':..., 'name':..., 'conf':...}, ...]
        self._overlay_rejected = []     # [(x1,y1,x2,y2,conf,track_id, reason), ...]
        self._overlay_scale = (1.0, 1.0)
        
        # ── Liveness Biometrics ──
        self.liveness_detector = LivenessDetector()

        # ── Async verifier state ──
        self._verifier_lock = threading.Lock()
        self._verifier_confirmed = []   # verified human boxes from YOLOv8m
        self._verifier_screens = []     # verified screen boxes from YOLOv8m
        self._verifier_frame = None
        self._verifier_busy = False
        self._verifier_thread = threading.Thread(target=self._verifier_loop, daemon=True)
        self._verifier_thread.start()

        # ── Hardware info ──
        self.hw_info = {
            'device': self._device,
            'gpu_name': gpu_name,
            'vram': vram,
            'fp16': self._use_half,
            'infer_size': self._infer_size[0]
        }

    # ── Background Verifier Loop ──────────────────────────────────────

    def _verifier_loop(self):
        """YOLOv8m runs continuously in background, verifying detections."""
        while True:
            frame = None
            with self._verifier_lock:
                if self._verifier_frame is not None:
                    frame = self._verifier_frame.copy()
                    self._verifier_frame = None
                    self._verifier_busy = True

            if frame is None:
                time.sleep(0.05)
                continue

            try:
                results = self.model_secondary(
                    frame, conf=0.45, iou=0.5, verbose=False,
                    half=self._use_half, device=self._device,
                    classes=[0, 67]  # detect persons and cell phones
                )
                humans = []
                screens = []
                for r in results:
                    for box in r.boxes:
                        cls = int(box.cls[0])
                        conf = float(box.conf[0])
                        coords = box.xyxy[0].cpu().numpy().tolist()
                        if cls == 0:
                            humans.append(coords + [conf])
                        else:
                            screens.append(coords + [conf])

                with self._verifier_lock:
                    self._verifier_confirmed = humans
                    self._verifier_screens = screens
                    self._verifier_busy = False
            except Exception as e:
                print(f"[VERIFIER] Error: {e}")
                with self._verifier_lock:
                    self._verifier_busy = False

    # ── Light Analysis ────────────────────────────────────────────────

    def _is_night_time(self):
        hour = datetime.now().hour
        return hour >= config.NIGHT_START_HOUR or hour < config.NIGHT_END_HOUR

    def analyze_light(self, frame):
        """Physical Source Analysis: Un-foolable LED vs Sunlight Detection."""
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        brightness = float(np.mean(gray))
        
        # 1. Darkness Check
        if brightness < config.BRIGHTNESS_THRESHOLD:
            self.light_status = "Dark"
            return self.light_status

        # 2. Night Time Override (Sun is down!)
        if self._is_night_time():
            self.light_status = "Artificial Light"
            return self.light_status

        h, w = frame.shape[:2]
        total_pixels = h * w
        
        # 3. The "Blowout" Size Test (Massive Sunlight)
        # Identify fully saturated pixels (e.g. direct sky visibility or massive sun beam)
        _, blowout_mask = cv2.threshold(gray, 240, 255, cv2.THRESH_BINARY)
        blowout_ratio = cv2.countNonZero(blowout_mask) / float(total_pixels)
        
        # If >2% of the sensor is completely blown out to pure white, 
        # it is overwhelmingly likely to be a window. Tube lights are thin strings of pixels.
        if blowout_ratio > 0.02:
            self.light_status = "Natural Sunlight"
            return self.light_status

        # 4. Source Isolation (Ignore Room Walls entirely)
        # Find the 95th brightness percentile. This represents the actual Light Source
        # (the tube light bulb, or the window slit) and totally ignores the surrounding blue walls.
        percentile_95 = np.percentile(gray, 95)
        
        # 5. Diffuse Light Fallback
        # If the highest peak isn't intensely bright (> 150), it means the light is highly diffuse
        # (e.g., cloudy day, bouncing light). The whole room is evenly lit.
        if percentile_95 < 150:
            x1, y1 = int(config.WINDOW_ZONE[0] * w), int(config.WINDOW_ZONE[1] * h)
            x2, y2 = int(config.WINDOW_ZONE[2] * w), int(config.WINDOW_ZONE[3] * h)
            window_region = frame[y1:y2, x1:x2]
            
            if window_region.size > 0:
                b_mean = float(np.mean(window_region[:, :, 0]))
                r_mean = float(np.mean(window_region[:, :, 2]))
                ratio = b_mean / (r_mean + 1e-6)
                if ratio > 1.05:
                    self.light_status = "Natural Sunlight"
                else:
                    self.light_status = "Artificial Light"
            else:
                self.light_status = "Artificial Light"
            return self.light_status

        # 6. Core Source Color Check
        # Mask out everything except the absolute brightest 5% of pixels
        _, source_mask = cv2.threshold(gray, percentile_95, 255, cv2.THRESH_BINARY)
        
        # Calculate BGR only inside the peak source (the "Bulb" or "Window Center" itself)
        # Because we only check the source, we bypass 'blue walls' tricking the camera
        source_pixels_b = frame[:, :, 0][source_mask == 255]
        source_pixels_r = frame[:, :, 2][source_mask == 255]
        
        if len(source_pixels_b) == 0:
             self.light_status = "Artificial Light"
             return self.light_status
             
        peak_b = float(np.mean(source_pixels_b))
        peak_r = float(np.mean(source_pixels_r))
        
        ratio = peak_b / (peak_r + 1e-6)
        
        # Tube lights & Indoor light are perfectly neutral (Ratio ~ 1.0)
        # Real Daylight Sky is rich in blue (Ratio > 1.15)
        if ratio > 1.15:
            self.light_status = "Natural Sunlight"
        else:
            self.light_status = "Artificial Light"
            
        return self.light_status

    # ── Email Alerting ────────────────────────────────────────────────

    def trigger_alert(self):
        if not self.alert_sent:
            self.alert_sent = True
            threading.Thread(target=self._send_email_alert, daemon=True).start()
            threading.Thread(target=self._send_whatsapp_alert, daemon=True).start()
            threading.Thread(target=self._send_push_alert, daemon=True).start()

    def _send_push_alert(self):
        subject = f"ENERGY ALERT: {config.ROOM_NAME}"
        body = f"Lights are ON in {config.ROOM_NAME}, but no human detected for {config.ALERT_DELAY_SECONDS}s."
        try:
            push_service.broadcast_push_alert(subject, body)
        except Exception as e:
            print(f"[ERROR] Push Delivery Failed: {e}")

    def _send_email_alert(self):
        receiver = config.RECEIVER_EMAIL
        subject = f"ENERGY ALERT: {config.ROOM_NAME}"
        body = (f"The Artificial Lights are ON in {config.ROOM_NAME}, "
                f"but no human presence has been detected for over {config.ALERT_DELAY_SECONDS} seconds.")

        print(f"\n[ALERT!!!] {subject}")
        print(f"[ALERT] Sending to: {receiver}")

        try:
            msg = MIMEText(body + f"\nTime: {datetime.now().strftime('%H:%M:%S')}")
            msg['Subject'] = subject
            msg['From'] = config.SENDER_EMAIL
            msg['To'] = receiver
            with smtplib.SMTP_SSL('smtp.gmail.com', 465) as server:
                server.login(config.SENDER_EMAIL, config.SENDER_PASSWORD)
                server.send_message(msg)
            print(f"[SUCCESS] Email Alert Sent to {receiver}!")
        except Exception as e:
            print(f"[ERROR] Email Failed: {e}")

    def _send_whatsapp_alert(self):
        receiver = getattr(config, 'WHATSAPP_RECEIVER_NUMBER', None)
        
        # Always hot-load from settings.json to ensure the latest dynamically saved value is used
        try:
            import json, os
            settings_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'settings.json')
            if os.path.exists(settings_path):
                with open(settings_path, 'r') as f:
                    settings = json.load(f)
                    if 'whatsapp_receiver' in settings:
                        receiver = settings['whatsapp_receiver']
        except Exception:
            pass

        if not receiver:
            print("[ERROR] WhatsApp receiver number not configured.")
            return

        subject = f"ENERGY ALERT: {config.ROOM_NAME}"
        body = (f"The Artificial Lights are ON in {config.ROOM_NAME}, "
                f"but no human presence has been detected for over {config.ALERT_DELAY_SECONDS} seconds.\n"
                f"Time: {datetime.now().strftime('%H:%M:%S')}")
                
        message = f"*{subject}*\n\n{body}"
        print(f"\n[ALERT!!!] {subject}")
        print(f"[ALERT] WhatsApp sending to: {receiver}")

        try:
            # Using pywhatkit's built-in window management is usually more reliable
            # than mixing it with raw pyautogui calls. 
            # wait_time=25 allows the WhatsApp Web page to load fully.
            # tab_close=True tells pywhatkit to close it after sending.
            # close_time=5 gives the browser 5 seconds to process the send before closing.
            print(f"[INFO] Opening WhatsApp Web... waiting 25s for page to load.")
            pywhatkit.sendwhatmsg_instantly(
                phone_no=receiver, 
                message=message, 
                wait_time=25, 
                tab_close=True, 
                close_time=5
            )
            
            print(f"[SUCCESS] WhatsApp Alert Sent to {receiver}!")
        except Exception as e:
            print(f"[ERROR] WhatsApp Failed. Check internet or browser focus. Details: {e}")

    def send_test_email(self):
        receiver = config.RECEIVER_EMAIL
        subject = f"[TEST] VisionCore Lab Monitor - {config.ROOM_NAME}"
        body = (f"This is a test email from VisionCore Lab Monitor.\n"
                f"Room: {config.ROOM_NAME}\n"
                f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
                f"If you received this, your alert system is working correctly!")
        print(f"[TEST] Sending test email to: {receiver}")
        try:
            msg = MIMEText(body)
            msg['Subject'] = subject
            msg['From'] = config.SENDER_EMAIL
            msg['To'] = receiver
            with smtplib.SMTP_SSL('smtp.gmail.com', 465) as server:
                server.login(config.SENDER_EMAIL, config.SENDER_PASSWORD)
                server.send_message(msg)
            print(f"[SUCCESS] Test email sent to {receiver}!")
            return True, f"Test email sent to {receiver}"
        except Exception as e:
            print(f"[ERROR] Test email failed: {e}")
            return False, str(e)

    def log_energy_waste(self, duration):
        os.makedirs('reports', exist_ok=True)
        file_path = 'reports/energy_audit.csv'
        with open(file_path, mode='a', newline='') as f:
            import csv
            writer = csv.writer(f)
            if f.tell() == 0:
                writer.writerow(['Timestamp', 'Room', 'Duration_Seconds', 'Status'])
            writer.writerow([datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                             config.ROOM_NAME, round(duration, 2), 'ALERT_SENT'])

    # ── Core Detection Pipeline ───────────────────────────────────────

    def process_frame(self, frame):
        """Run primary tracker + feed verifier. Returns raw frame (no drawing)."""
        t_start = time.time()
        h, w = frame.shape[:2]
        infer_w, infer_h = self._infer_size
        scale_x = w / infer_w
        scale_y = h / infer_h

        # ── Resize for inference ──
        small = cv2.resize(frame, (infer_w, infer_h))

        # ── Primary: YOLOv8s with ByteTrack ──
        try:
            results = self.model_primary.track(
                small, conf=0.45, iou=0.5, verbose=False,
                half=self._use_half, device=self._device,
                persist=True, tracker="bytetrack.yaml",
                classes=[0]  # only track persons
            )
        except Exception:
            # Fallback to plain detect if tracking fails
            results = self.model_primary(
                small, conf=0.45, iou=0.5, verbose=False,
                half=self._use_half, device=self._device,
                classes=[0]
            )

        # ── Extract tracked humans ──
        tracked_humans = []
        for r in results:
            for box in r.boxes:
                cls = int(box.cls[0])
                if cls == 0:
                    conf = float(box.conf[0])
                    coords = box.xyxy[0].cpu().numpy().tolist()
                    track_id = int(box.id[0]) if box.id is not None else -1
                    tracked_humans.append(coords + [conf, track_id])

        with self._verifier_lock:
            verified = list(self._verifier_confirmed)
            verified_screens_raw = list(self._verifier_screens)

        # ── Extract all non-human objects (for TV filtering & overlay) ──
        all_objects = []
        try:
            # Run a separate full-class detect for context with hypersensitive threshold (0.10)
            results_full = self.model_primary(
                small, conf=0.10, iou=0.45, verbose=False,
                half=self._use_half, device=self._device
            )
            for r in results_full:
                for box in r.boxes:
                    cls = int(box.cls[0])
                    if cls != 0:
                        conf = float(box.conf[0])
                        coords = box.xyxy[0].cpu().numpy().tolist()
                        name = self.model_names[cls]
                        all_objects.append({'coords': coords, 'conf': conf, 'name': name})
        except Exception:
            pass

        screens = [obj for obj in all_objects if obj['name'] in ['tv', 'laptop', 'monitor', 'cell phone', 'remote', 'book']]
        
        # Add high-accuracy verifier screens
        for vs in verified_screens_raw:
            screens.append({'coords': vs[:4], 'conf': vs[4], 'name': 'cell phone'})

        # ── Consensus & Reality Check: tracker + verifier + poster check ──
        valid_humans = []
        rejected_humans = []
        
        current_track_ids = set()

        for th in tracked_humans:
            box_t = th[:4]
            conf_t = th[4]
            tid = th[5]
            
            if tid != -1:
                current_track_ids.add(tid)

            # 1. Screen Containment Check
            is_on_screen = False
            # HIGH CONFIDENCE OVERRIDE: If the tracker is very sure (>80%), trust the human.
            if conf_t < 0.80:
                for screen in screens:
                    is_phone = (screen['name'] == 'cell phone')
                    if _is_inside_screen(box_t, screen['coords'], is_phone=is_phone):
                        is_on_screen = True
                        screen_type = screen['name']
                        break
            
            if is_on_screen:
                print(f"[AI-REJECT] ID:{tid} Rejected: inside {screen_type} (Spoof/Overlap)")
                rejected_humans.append(box_t + [conf_t, tid, "SCREEN"])
                continue

            # 2. Consensus Logic (Tracker + Verifier)
            is_valid_human = False
            final_conf = conf_t
            if conf_t >= 0.75:
                is_valid_human = True
            else:
                for vh in verified:
                    if _compute_iou(box_t, vh[:4]) >= 0.3:
                        is_valid_human = True
                        final_conf = (conf_t + vh[4]) / 2.0
                        break
            
            if not is_valid_human:
                # Log only once every 30 frames for low-confidence trackers
                if tid != -1 and (time.time() % 1.0 < 0.1): 
                     print(f"[AI-DEBUG] ID:{tid} Low Conf ({conf_t:.2f}) - Waiting for verifier...")
                continue

            # 3. Aspect Ratio Check Filter
            bx1, by1, bx2, by2 = box_t
            box_w = (bx2 - bx1) * scale_x
            box_h = (by2 - by1) * scale_y
            aspect = box_h / (box_w + 1e-6)
            if aspect < 0.7:
                # Silently reject non-human shapes to avoid cluttering UI
                continue

            # 4. Static Poster Check (Temporal) — VERY CONSERVATIVE
            is_poster = False
            if tid != -1:
                cx = (bx1 + bx2) / 2.0
                cy = (by1 + by2) / 2.0
                w = bx2 - bx1
                h = by2 - by1
                
                if tid not in self._human_track_history:
                    self._human_track_history[tid] = deque(maxlen=60)
                
                history = self._human_track_history[tid]
                history.append((cx, cy, w, h))
                
                if len(history) == history.maxlen:
                    history_arr = np.array(history)
                    std_devs = np.std(history_arr, axis=0)
                    
                    if np.all(std_devs < 0.1):
                        is_poster = True
            
            if is_poster:
                print(f"[AI-REJECT] ID:{tid} Rejected: STATIC (Poster detected)")
                rejected_humans.append(box_t + [final_conf, tid, "STATIC"])
                continue

            # 5. Face Liveness Check (Anti-Spoofing via Biometrics)
            is_spoof = False
            if tid != -1: 
                # Crop the person from the original high-res frame
                orig_x1, orig_y1 = int(bx1 * scale_x), int(by1 * scale_y)
                orig_x2, orig_y2 = int(bx2 * scale_x), int(by2 * scale_y)
                crop = frame[max(0, orig_y1):orig_y2, max(0, orig_x1):orig_x2]
                
                if crop.size > 0:
                    status, reason = self.liveness_detector.check_liveness(tid, crop)
                    if status == "SPOOF":
                        is_spoof = True
                        print(f"[AI-REJECT] ID:{tid} Rejected: SPOOF ({reason})")
            
            if is_spoof:
                rejected_humans.append(box_t + [final_conf, tid, "SPOOF"])
                continue

            # If we reached here, it's a valid human
            if time.time() % 1.0 < 0.1: # Heartbeat print every ~1 second
                 print(f"[AI-VALID] ID:{tid} Person detected (Conf:{final_conf:.2f})")
            
            valid_humans.append(box_t + [final_conf, tid])
            
        # Cleanup old tracks (tracking history + liveness state)
        for old_tid in list(self._human_track_history.keys()):
            if old_tid not in current_track_ids:
                del self._human_track_history[old_tid]
                self.liveness_detector.reset_track(old_tid)

        # ── Feed verifier in background ──
        with self._verifier_lock:
            if not self._verifier_busy:
                self._verifier_frame = small.copy()

        # ── Update overlay data (thread-safe) ──
        with self._overlay_lock:
            self._overlay_humans = valid_humans
            self._overlay_objects = all_objects
            self._overlay_rejected = rejected_humans
            self._overlay_scale = (scale_x, scale_y)

        # ── Temporal count smoothing (majority vote over last 10 frames) ──
        raw_count = len(valid_humans)
        self._count_history.append(raw_count)
        if len(self._count_history) >= 3:
            # Use median for stability
            sorted_counts = sorted(self._count_history)
            mid = len(sorted_counts) // 2
            self.person_count = sorted_counts[mid]
        else:
            self.person_count = raw_count

        # ── Light analysis & alerting ──
        light = self.analyze_light(frame)
        current_time = time.time()

        if self.person_count > 0:
            self.last_seen_time = current_time
            self.is_energy_wasted = False
            self.alert_sent = False
        else:
            empty_duration = current_time - self.last_seen_time
            # ONLY waste if Artificial Light is ON and room is Empty
            if light == "Artificial Light" and empty_duration >= config.ALERT_DELAY_SECONDS:
                self.is_energy_wasted = True
                if not self.alert_sent:
                    self.trigger_alert()
                    self.log_energy_waste(empty_duration)
            else:
                # If it is Dark or Natural or just started being empty, no waste.
                self.is_energy_wasted = False

        # ── Track AI FPS ──
        t_elapsed = time.time() - t_start
        self._fps_ring.append(1.0 / max(t_elapsed, 1e-6))
        self._ai_fps = round(sum(self._fps_ring) / len(self._fps_ring), 1)

        return frame

    # ── Draw Overlay (called by stream thread — never blocks AI) ─────

    def draw_overlay(self, frame):
        """Draw detection boxes onto a raw frame. Called by the stream, not AI."""
        with self._overlay_lock:
            humans = list(self._overlay_humans)
            rejected = list(self._overlay_rejected)
            objects = list(self._overlay_objects)
            scale_x, scale_y = self._overlay_scale

        # ── Draw non-human objects ──
        for obj in objects:
            bx1, by1, bx2, by2 = obj['coords']
            x1o = int(bx1 * scale_x)
            y1o = int(by1 * scale_y)
            x2o = int(bx2 * scale_x)
            y2o = int(by2 * scale_y)
            cv2.rectangle(frame, (x1o, y1o), (x2o, y2o), (255, 165, 0), 1)
            cv2.putText(frame, f"{obj['name']} {obj['conf']:.0%}",
                        (x1o, y1o - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 165, 0), 1)

        # ── Draw rejected humans (Screen / Poster) ──
        for rej in rejected:
            bx1, by1, bx2, by2 = rej[:4]
            reason = rej[6]

            x1h = int(bx1 * scale_x)
            y1h = int(by1 * scale_y)
            x2h = int(bx2 * scale_x)
            y2h = int(by2 * scale_y)

            # Gray box for rejected
            cv2.rectangle(frame, (x1h, y1h), (x2h, y2h), (128, 128, 128), 2)
            label = f"IGNORED ({reason})"
            (lw, lh_t), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 2)
            cv2.rectangle(frame, (x1h, y1h - lh_t - 10), (x1h + lw, y1h), (128, 128, 128), -1)
            cv2.putText(frame, label, (x1h, y1h - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 2)

        # ── Draw humans with tracking IDs ──
        for human in humans:
            bx1, by1, bx2, by2 = human[:4]
            conf = human[4]
            tid = int(human[5]) if len(human) > 5 else -1

            x1h = int(bx1 * scale_x)
            y1h = int(by1 * scale_y)
            x2h = int(bx2 * scale_x)
            y2h = int(by2 * scale_y)

            # Green box with glow
            cv2.rectangle(frame, (x1h, y1h), (x2h, y2h), (0, 255, 0), 2)

            label = f"HUMAN {conf:.0%}"
            if tid >= 0:
                label = f"ID:{tid} {conf:.0%}"
            (lw, lh_t), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 2)
            cv2.rectangle(frame, (x1h, y1h - lh_t - 10), (x1h + lw, y1h), (0, 255, 0), -1)
            cv2.putText(frame, label, (x1h, y1h - 5),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 2)

        return frame
