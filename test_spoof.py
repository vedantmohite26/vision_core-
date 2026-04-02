import cv2
import time
import numpy as np
import os
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from logic.detector import RoomMonitor

def run_test():
    print("[TEST] Loading Detector...")
    detector = RoomMonitor()
    
    # Load our spoof image
    img_path = r"C:\Users\10323\.gemini\antigravity\brain\f0acc580-5757-4f06-a990-64ebb7394342\test_spoof_image_1774883851386.png"
    if not os.path.exists(img_path):
        print("Test image not found.")
        return
        
    base_img = cv2.imread(img_path)
    
    # We will simulate exactly 100 frames (~3 seconds at 30 fps) of a shaky hand holding a phone
    # We do this by randomly cropping and moving the frame by 5-15 pixels.
    h, w = base_img.shape[:2]
    crop_h, crop_w = h - 40, w - 40
    
    print("[TEST] Running simulated shaky hand holding phone for 100 frames...")
    final_humans = 0
    final_spoofer_count = 0
    
    for i in range(100):
        # Add continuous jitter (realistic hand shake)
        kx = int(10 * np.sin(i * 0.2)) + 15
        ky = int(15 * np.cos(i * 0.15)) + 15
        
        jittered_frame = base_img[ky:ky+crop_h, kx:kx+crop_w]
        
        # We need to preserve track IDs so YOLO byte tracker considers it the same person
        detector.process_frame(jittered_frame)
        
        # On the last few frames, check if they were filtered as fake 
        if i >= 95:
            with detector._overlay_lock:
                valid_humans = detector._overlay_humans
                rejected_humans = detector._overlay_rejected
                
            final_humans = len(valid_humans)
            final_spoofer_count = len(rejected_humans)
            print(f"Frame {i}: Valid Humans={final_humans}, Spoofed Humans Rejected={final_spoofer_count}")
            # Print the reason for rejection (e.g. STATIC or SCREEN)
            for r in rejected_humans:
                print(f" -> Rejected Reason: {r[-1]}")

    print("="*40)
    print(f"[TEST RESULT] Final Valid Humans: {final_humans}")
    print(f"[TEST RESULT] Final Fake Humans Rejected: {final_spoofer_count}")
    
    if final_humans == 0 and final_spoofer_count >= 1:
        print("[SUCCESS] Anti-Spoofing successfully ignored the 2D photo!")
    else:
        print("[FAIL] The logic either failed to detect the person completely or counted them as real.")

if __name__ == "__main__":
    run_test()
