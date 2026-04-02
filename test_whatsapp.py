import pywhatkit
import time
import pyautogui

# Read settings to get the number
try:
    import json
    with open('settings.json', 'r') as f:
        settings = json.load(f)
        receiver = settings.get('whatsapp_receiver', '')
except:
    receiver = ""

if not receiver:
    receiver = input("Enter WhatsApp number (with Country Code, e.g., +919876543210): ")

print(f"Testing WhatsApp message to: {receiver}")
print("1. Ensure you are LOGGED IN to WhatsApp Web on your DEFAULT browser.")
print("2. DO NOT touch your mouse or keyboard for the next 20 seconds.")
print("Starting in 3 seconds...")
time.sleep(3)

try:
    # Opens browser, types message, hits enter
    pywhatkit.sendwhatmsg_instantly(
        phone_no=receiver, 
        message="Test message from VisionCore!", 
        wait_time=15, 
        tab_close=False
    )
    
    # Sometimes pywhatkit misses the final 'enter' keypress if the page loads weirdly.
    # We add a fail-safe backup Enter press.
    print("Browser should be open. Waiting 2 seconds then forcing an extra Enter keypress...")
    time.sleep(2)
    pyautogui.press('enter')
    
    print("Success! Did the message go through?")
except Exception as e:
    print(f"Failed to send: {e}")
