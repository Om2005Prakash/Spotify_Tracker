import time
import datetime
import os
import json
import requests
import spotipy
from spotipy.oauth2 import SpotifyOAuth

# --- 1. CREDENTIALS & CONFIG ---
CLIENT_ID =
CLIENT_SECRET =
REDIRECT_URI = 'http://127.0.0.1:8080/callback'
SCOPE = 'user-read-playback-state'

GITHUB_TOKEN =
GIST_ID =

HISTORY_FILE = 'history.json'

# --- 2. HELPER FUNCTIONS ---
def fetch_gist_data():
    """Pulls the latest payload from your GitHub Gist."""
    url = f"https://api.github.com/gists/{GIST_ID}"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "X-GitHub-Api-Version": "2022-11-28"
    }
    try:
        response = requests.get(url, headers=headers)
        if response.status_code == 200:
            gist_data = response.json()
            content_str = gist_data['files']['flow_state.json']['content']
            return json.loads(content_str)
    except Exception as e:
        print(f"[ERROR] Could not fetch backup from Gist: {e}")
    return None

def load_local_history():
    """Loads local history from the file."""
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, 'r') as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def save_history(history):
    """Saves progress locally."""
    with open(HISTORY_FILE, 'w') as f:
        json.dump(history, f, indent=4)

def calculate_mean(history, today_str):
    """Calculates the average productive minutes of all previous days."""
    past_days = [mins for date, mins in history.items() if date != today_str]
    if not past_days:
        return 120  # Default to 2 hours if this is your very first day
    return int(sum(past_days) / len(past_days))

def update_gist(current_minutes, mean_minutes, date_str):
    """Pushes the JSON payload to your GitHub Gist."""
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "X-GitHub-Api-Version": "2022-11-28"
    }
    payload = {
        "date": date_str,
        "current_minutes": current_minutes,
        "mean_minutes": mean_minutes
    }
    data = {
        "files": {
            "flow_state.json": {
                "content": json.dumps(payload, indent=2)
            }
        }
    }
    url = f"https://api.github.com/gists/{GIST_ID}"
    try:
        requests.patch(url, headers=headers, json=data)
        print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] Cloud Sync -> Current: {current_minutes}m | Mean: {mean_minutes}m")
    except Exception as e:
        print(f"[ERROR] GitHub sync failed: {e}")

def sync_on_startup(today_str):
    """Compares local history with Gist and keeps the most updated one for today."""
    print("[INFO] Syncing data on startup...")
    history = load_local_history()
    local_today_mins = history.get(today_str, 0)
    
    gist_data = fetch_gist_data()
    gist_today_mins = 0
    
    # Check if the Gist actually has data for *today*
    if gist_data and gist_data.get('date') == today_str:
        gist_today_mins = gist_data.get('current_minutes', 0)
    
    # Logic: If Gist is higher, trust the Gist. Otherwise, trust Local.
    if gist_today_mins > local_today_mins:
        print(f"[SUCCESS] Gist has more recent data ({gist_today_mins}m). Overwriting local history ({local_today_mins}m).")
        history[today_str] = gist_today_mins
        save_history(history)
    else:
        print(f"[INFO] Local history ({local_today_mins}m) is up to date or starting fresh. Will overwrite Gist on next check.")
        
    return history

# --- 3. MAIN TRACKING LOOP ---
def main():
    sp_oauth = SpotifyOAuth(client_id=CLIENT_ID, client_secret=CLIENT_SECRET, redirect_uri=REDIRECT_URI, scope=SCOPE, open_browser=False)
    sp = spotipy.Spotify(auth_manager=sp_oauth)

    today_str = datetime.date.today().strftime("%Y-%m-%d")
    
    # 1. Sync local and cloud data right at startup
    history = sync_on_startup(today_str)
    
    # 2. Initialize today's banked seconds based on the synchronized history
    banked_seconds = history.get(today_str, 0) * 60 
    session_start_time = None

    print("\nStarting Flow State Tracker (60-second polling)...")

    while True:
        now = datetime.datetime.now()
        current_date_str = now.strftime("%Y-%m-%d")

        # Midnight Rollover Check
        if current_date_str != today_str:
            history[today_str] = int(banked_seconds / 60)
            save_history(history)
            
            today_str = current_date_str
            banked_seconds = 0
            session_start_time = now if session_start_time else None

        # Check Spotify API
        is_playing = False
        try:
            playback = sp.current_playback()
            if playback and playback.get('is_playing'):
                is_playing = True
        except spotipy.exceptions.SpotifyException as e:
            if e.http_status == 429:
                retry = int(e.headers.get('Retry-After', 60))
                print(f"Rate limited! Pausing for {retry} seconds.")
                time.sleep(retry)
                continue
        except Exception as e:
            print(f"API Error: {e}")

        # Calculate time
        if is_playing:
            if session_start_time is None:
                session_start_time = now  # Session just started
            session_duration = (now - session_start_time).total_seconds()
            total_seconds_today = banked_seconds + session_duration
        else:
            if session_start_time is not None:
                # Session just ended, bank the accumulated time
                session_duration = (now - session_start_time).total_seconds()
                banked_seconds += session_duration
                session_start_time = None
            total_seconds_today = banked_seconds

        current_minutes = int(total_seconds_today / 60)
        
        # Save locally and push to cloud
        history[today_str] = current_minutes
        save_history(history)
        mean_minutes = calculate_mean(history, today_str)
        update_gist(current_minutes, mean_minutes, today_str)

        # Wait exactly 60 seconds before checking again
        time.sleep(60)

if __name__ == '__main__':
    main()