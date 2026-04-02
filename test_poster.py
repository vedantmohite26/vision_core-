import sys
import os
import cv2
import numpy as np
import time

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from logic.detector import RoomMonitor

def main():
    print("Testing Poster Filtering Logic...")
    monitor = RoomMonitor()
    time.sleep(2) # wait for models to load and warmup
    
    img_path = 'OIP.jpeg'
    img = cv2.imread(img_path)
    if img is None:
        print(f"Test image {img_path} not found.")
        return

    print("Feeding static image 120 times (simulating video at 30fps)...")
    
    for i in range(120):
        frame = img.copy()
        monitor.process_frame(frame)
        
        if (i+1) % 30 == 0:
            print(f"--- Frame {i+1} ---")
            print(f"Reported Person Count: {monitor.person_count}")
            with monitor._overlay_lock:
                print(f"Active Valid Humans: {len(monitor._overlay_humans)}")
                print(f"Ignored Humans: {len(monitor._overlay_rejected)}")
                for r in monitor._overlay_rejected:
                    print(f"  -> Ignored Reason: {r[6]} (Conf: {r[4]:.2f})")

if __name__ == '__main__':
    main()
