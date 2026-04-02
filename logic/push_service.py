import os
import json
from pywebpush import webpush, WebPushException

# Paths
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUBSCRIPTIONS_FILE = os.path.join(BASE_DIR, 'subscriptions.json')
VAPID_KEYS_FILE = os.path.join(BASE_DIR, 'vapid_keys.json')

_vapid_keys = {}
_push_subscriptions = []

def load_keys():
    global _vapid_keys
    if os.path.exists(VAPID_KEYS_FILE):
        try:
            with open(VAPID_KEYS_FILE, 'r') as f:
                _vapid_keys = json.load(f)
        except Exception as e:
            print("[ERROR] Failed to load VAPID keys:", e)

def get_public_key():
    if not _vapid_keys:
        load_keys()
    return _vapid_keys.get('public_key', '')

def load_subscriptions():
    global _push_subscriptions
    if os.path.exists(SUBSCRIPTIONS_FILE):
        try:
            with open(SUBSCRIPTIONS_FILE, 'r') as f:
                _push_subscriptions = json.load(f)
        except Exception:
            pass

def save_subscriptions():
    try:
        with open(SUBSCRIPTIONS_FILE, 'w') as f:
            json.dump(_push_subscriptions, f)
    except Exception as e:
        print("[ERROR] Failed to save subscriptions:", e)

def add_subscription(sub_info):
    if not _push_subscriptions:
        load_subscriptions()
    
    for s in _push_subscriptions:
        if s.get('endpoint') == sub_info.get('endpoint'):
            return False # already exists
            
    _push_subscriptions.append(sub_info)
    save_subscriptions()
    return True

def broadcast_push_alert(title, body):
    if not _vapid_keys:
        load_keys()
    if not _push_subscriptions:
        load_subscriptions()
        
    if not _vapid_keys or not _push_subscriptions:
        return
    
    dead_subs = []
    
    # pywebpush expects a file path for PEM keys, not the raw string contents.
    pem_path = os.path.join(BASE_DIR, 'temp_vapid_private.pem')
    try:
        with open(pem_path, 'w') as f:
            f.write(_vapid_keys.get("private_key_pem"))
            
        for sub in list(_push_subscriptions):
            try:
                webpush(
                    subscription_info=sub,
                    data=json.dumps({"title": title, "body": body, "url": "/monitor"}),
                    vapid_private_key=pem_path,
                    vapid_claims={"sub": "mailto:admin@example.com"},
                    ttl=86400
                )
                print(f"[SUCCESS] Push Notification sent to endpoint: {sub.get('endpoint')[:30]}...")
            except WebPushException as ex:
                if ex.response is not None and ex.response.status_code in [404, 410]:
                    dead_subs.append(sub)
                else:
                    body = ex.response.text if ex.response else ""
                    print(f"[ERROR] Push failed: {ex}. Response body: {body}")
            except Exception as e:
                print("[ERROR] Push failed unknown:", e)
    finally:
        if os.path.exists(pem_path):
            os.remove(pem_path)
            
    if dead_subs:
        for ds in dead_subs:
            if ds in _push_subscriptions:
                _push_subscriptions.remove(ds)
        save_subscriptions()
