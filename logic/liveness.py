"""
Face Anti-Spoofing / Liveness Detector
======================================
Uses OpenCV Haar cascade for face detection + multi-signal texture/frequency
analysis to distinguish REAL 3D faces from 2D photos/screens.

Signals used:
1. Texture Analysis (LBP variance) — real faces have richer micro-textures
2. Frequency Analysis (Laplacian) — screens/photos have different sharpness profiles  
3. Color Distribution (HSV saturation) — screens emit unnaturally uniform color
4. Temporal EAR (Eye Aspect Ratio) variance — real eyes blink, photos don't
5. Temporal Head Pose variance — real heads micro-move, photos are rigid
"""

import cv2
import numpy as np
from collections import defaultdict, deque


class LivenessDetector:
    """
    Detects if a tracked person crop is a REAL human or a SPOOF (photo/screen).
    
    Uses two layers:
      Layer 1: Per-frame texture/frequency analysis (instant)
      Layer 2: Temporal biometric tracking (blink + head micro-motion over time)
    """
    
    def __init__(self):
        # Face detector for finding faces inside person crops
        self.face_cascade = cv2.CascadeClassifier(
            cv2.data.haarcascades + 'haarcascade_frontalface_default.xml'
        )
        self.eye_cascade = cv2.CascadeClassifier(
            cv2.data.haarcascades + 'haarcascade_eye.xml'
        )
        
        # Per-track-ID state for temporal analysis
        self.history = defaultdict(lambda: {
            'eye_history': deque(maxlen=45),      # eye-open ratio over time
            'face_pos_history': deque(maxlen=45),  # face center positions
            'texture_scores': deque(maxlen=20),    # LBP texture variance
            'freq_scores': deque(maxlen=20),       # Laplacian sharpness
            'sat_scores': deque(maxlen=20),        # HSV saturation spread
            'face_frames': 0,
            'is_real': False,
            'is_spoof': False,
            'spoof_score': 0.0,    # accumulated spoof evidence (0-1)
            'real_score': 0.0,     # accumulated real evidence (0-1)
        })
    
    def _compute_lbp_variance(self, gray_face):
        """
        Local Binary Pattern variance — real skin has rich, varied micro-textures.
        Photos/screens have smoother, more uniform texture due to pixel grid.
        """
        h, w = gray_face.shape
        if h < 20 or w < 20:
            return 0.0
        
        # Simple LBP: compare each pixel to its neighbors
        center = gray_face[1:-1, 1:-1].astype(np.float32)
        
        neighbors = [
            gray_face[0:-2, 0:-2],  # top-left
            gray_face[0:-2, 1:-1],  # top
            gray_face[0:-2, 2:],    # top-right
            gray_face[1:-1, 2:],    # right
            gray_face[2:, 2:],      # bottom-right
            gray_face[2:, 1:-1],    # bottom
            gray_face[2:, 0:-2],    # bottom-left
            gray_face[1:-1, 0:-2],  # left
        ]
        
        lbp = np.zeros_like(center, dtype=np.uint8)
        for i, n in enumerate(neighbors):
            lbp |= ((n.astype(np.float32) >= center).astype(np.uint8) << i)
        
        # Variance of LBP histogram — higher = richer texture = more likely real
        hist = np.histogram(lbp, bins=256, range=(0, 256))[0].astype(np.float32)
        hist /= (hist.sum() + 1e-6)
        return float(np.var(hist))
    
    def _compute_frequency_score(self, gray_face):
        """
        Laplacian variance — measures sharpness/frequency content.
        Screens add moire patterns; photos lose high-freq detail.
        Real faces have a natural frequency distribution.
        """
        if gray_face.shape[0] < 10 or gray_face.shape[1] < 10:
            return 0.0
        lap = cv2.Laplacian(gray_face, cv2.CV_64F)
        return float(np.var(lap))
    
    def _compute_saturation_spread(self, face_bgr):
        """
        HSV saturation analysis — screens emit light with unnaturally uniform 
        saturation. Real skin under ambient light has varied saturation.
        """
        hsv = cv2.cvtColor(face_bgr, cv2.COLOR_BGR2HSV)
        sat = hsv[:, :, 1].astype(np.float32)
        return float(np.std(sat))
    
    def _detect_eyes_ratio(self, gray_face):
        """
        Detect eyes and return a ratio of eye-region openness.
        Returns (eyes_found, eye_aspect_proxy).
        """
        eyes = self.eye_cascade.detectMultiScale(
            gray_face, scaleFactor=1.1, minNeighbors=3, minSize=(8, 8)
        )
        
        if len(eyes) >= 2:
            # Sort by y to get the two highest (actual eyes, not nostrils)
            eyes = sorted(eyes, key=lambda e: e[1])[:2]
            # Proxy for eye openness: height/width ratio of eye regions
            ratios = []
            for (ex, ey, ew, eh) in eyes:
                ratios.append(eh / (ew + 1e-6))
            return True, np.mean(ratios)
        elif len(eyes) == 1:
            ex, ey, ew, eh = eyes[0]
            return True, eh / (ew + 1e-6)
        else:
            return False, 0.0
    
    def check_liveness(self, track_id, crop_img):
        """
        Main entry point. Analyzes a person crop for liveness.
        
        Returns: (status, reason)
            status: "REAL", "SPOOF", "UNKNOWN", "NO_FACE"
            reason: human-readable explanation
        """
        state = self.history[track_id]
        
        # Fast exit if already decided
        if state['is_real']:
            return "REAL", "Liveness confirmed"
        if state['is_spoof']:
            return "SPOOF", "2D spoof detected"
        
        # Ensure minimum crop size
        h, w = crop_img.shape[:2]
        if h < 30 or w < 20:
            return "UNKNOWN", "Crop too small"
        
        gray = cv2.cvtColor(crop_img, cv2.COLOR_BGR2GRAY)
        
        # Detect face within the person crop
        faces = self.face_cascade.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=4, minSize=(25, 25)
        )
        
        if len(faces) == 0:
            # No face found in this crop — can't judge liveness
            return "NO_FACE", "No face detected in crop"
        
        # Use the largest face
        fx, fy, fw, fh = max(faces, key=lambda f: f[2] * f[3])
        face_gray = gray[fy:fy+fh, fx:fx+fw]
        face_bgr = crop_img[fy:fy+fh, fx:fx+fw]
        
        state['face_frames'] += 1
        
        # ── Layer 1: Per-frame texture/frequency analysis ──
        
        lbp_var = self._compute_lbp_variance(face_gray)
        freq_score = self._compute_frequency_score(face_gray)
        sat_spread = self._compute_saturation_spread(face_bgr)
        
        state['texture_scores'].append(lbp_var)
        state['freq_scores'].append(freq_score)
        state['sat_scores'].append(sat_spread)
        
        # ── Layer 2: Temporal biometric tracking ──
        
        # Eye detection
        eyes_found, eye_ratio = self._detect_eyes_ratio(face_gray)
        if eyes_found:
            state['eye_history'].append(eye_ratio)
        
        # Face position tracking (for head micro-motion)
        face_cx = fx + fw / 2.0
        face_cy = fy + fh / 2.0
        state['face_pos_history'].append((face_cx / w, face_cy / h))  # normalized
        
        # Need enough frames before judging
        if state['face_frames'] < 12:
            return "UNKNOWN", f"Analyzing liveness ({state['face_frames']}/12)..."
        
        # ── Scoring ──
        
        # Texture score: real faces have LBP variance typically > 0.0003
        avg_texture = np.mean(list(state['texture_scores']))
        
        # Eye blink detection: variance in eye ratio over time
        eye_var = 0.0
        if len(state['eye_history']) >= 8:
            eye_var = float(np.var(list(state['eye_history'])))
        
        # Head micro-motion: variance in face position
        pose_var = 0.0
        if len(state['face_pos_history']) >= 10:
            positions = np.array(list(state['face_pos_history']))
            pose_var = float(np.var(positions[:, 0]) + np.var(positions[:, 1]))
        
        # Average saturation spread
        avg_sat = np.mean(list(state['sat_scores'])) if state['sat_scores'] else 0.0
        
        # ── Decision Logic ──
        
        # Strong REAL signals (any one is sufficient)
        if eye_var > 0.001:
            state['is_real'] = True
            return "REAL", "Eye blink detected"
        
        if pose_var > 0.0008:
            state['is_real'] = True
            return "REAL", "Head micro-motion detected"
        
        # After enough frames, check texture-based signals
        if state['face_frames'] >= 20:
            # Real faces have richer texture variation
            if avg_texture > 0.0004 and avg_sat > 25.0:
                state['real_score'] += 0.15
            elif avg_texture < 0.00015:
                state['spoof_score'] += 0.1
            
            # Screens often have very high or very low frequency scores
            avg_freq = np.mean(list(state['freq_scores']))
            if avg_freq < 5.0:  # Very blurry — likely a distant photo
                state['spoof_score'] += 0.05
        
        # After 35+ frames with zero biometric activity → likely spoof
        if state['face_frames'] >= 35:
            if eye_var < 0.0001 and pose_var < 0.00005:
                state['spoof_score'] += 0.2
            
            if state['spoof_score'] >= 0.5:
                state['is_spoof'] = True
                return "SPOOF", f"Photo/screen spoof (no blink, no motion, texture={avg_texture:.5f})"
        
        # After 50+ frames, if still no real evidence, mark as spoof
        if state['face_frames'] >= 50:
            if state['real_score'] < 0.1 and eye_var < 0.0002 and pose_var < 0.0002:
                state['is_spoof'] = True
                return "SPOOF", "No liveness signals after extended observation"
        
        return "UNKNOWN", f"Tracking liveness (eyes={eye_var:.5f}, pose={pose_var:.5f})"
    
    def reset_track(self, track_id):
        """Reset liveness state for a track that has been lost/re-assigned."""
        if track_id in self.history:
            del self.history[track_id]
