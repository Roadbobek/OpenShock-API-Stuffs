import os
import time
import requests
from dotenv import load_dotenv

load_dotenv()

API_TOKEN = os.environ["OPENSHOCK_API_TOKEN"]
SHOCKER_UUID = os.environ["OPENSHOCK_SHOCKER_UUID"]
CONTROL_URL = "https://api.openshock.app/2/shockers/control"

session = requests.Session()
session.headers.update({
    "OpenShockToken": API_TOKEN,
    "Content-Type": "application/json",
})


def warmup():
    """Open TCP + TLS connection ahead of time so the first command is fast."""
    t0 = time.perf_counter()
    session.get("https://api.openshock.app/1", timeout=5)
    print(f"TLS warmed up in {(time.perf_counter() - t0) * 1000:.0f} ms")


def send_command(cmd_type="Vibrate", intensity=50, duration=0.5, exclusive=False):
    if not 0.3 <= duration <= 30.0:
        raise ValueError("duration must be between 0.3 and 30.0 seconds.")
    duration_ms = round(duration * 1000)

    t0 = time.perf_counter()
    resp = session.post(
        CONTROL_URL,
        json={
            "shocks": [
                {
                    "id": SHOCKER_UUID,
                    "type": cmd_type,        # "Stop", "Shock", "Vibrate", "Sound"
                    "intensity": intensity,  # 0-100
                    "duration": duration_ms, # 300-30000 ms (from 0.3-30.0 s)
                    "exclusive": exclusive,
                }
            ],
            "customName": "python-script",
        },
        timeout=5,
    )
    resp.raise_for_status()
    ms = (time.perf_counter() - t0) * 1000
    print(f"Sent {cmd_type}: {intensity} for {duration:g}s -> {resp.status_code} ({ms:.0f} ms)")
    return resp


if __name__ == "__main__":
    warmup()
    # Keep calling send_command() inside this same running process to reuse TLS:
    while True:
        send_command("Vibrate", intensity=50, duration=0.5)
        time.sleep(0.5)
