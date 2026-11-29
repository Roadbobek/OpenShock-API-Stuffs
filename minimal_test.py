import os
import time
import requests
from dotenv import load_dotenv

load_dotenv()

API_TOKEN = os.environ["OPENSHOCK_API_TOKEN"]
SHOCKER_UUID = os.environ["OPENSHOCK_SHOCKER_UUID"]

CMD_TYPE = "Vibrate"  # "Stop", "Shock", "Vibrate", "Sound"
INTENSITY = 50        # 0-100
DURATION = 0.5        # 0.3-30.0 seconds
EXCLUSIVE = False

if not 0.3 <= DURATION <= 30.0:
    raise ValueError("DURATION must be between 0.3 and 30.0 seconds.")
duration_ms = round(DURATION * 1000)

print(f"Sending {CMD_TYPE}: {INTENSITY} for {DURATION:g}s...")
t0 = time.perf_counter()

resp = requests.post(
    "https://api.openshock.app/2/shockers/control",
    headers={
        "OpenShockToken": API_TOKEN,
        "Content-Type": "application/json",
    },
    json={
        "shocks": [
            {
                "id": SHOCKER_UUID,
                "type": CMD_TYPE,
                "intensity": INTENSITY,
                "duration": duration_ms,
                "exclusive": EXCLUSIVE,
            }
        ],
        "customName": "python-script",
    },
    timeout=5,
)

resp.raise_for_status()
ms = (time.perf_counter() - t0) * 1000
print(f"Sent {CMD_TYPE}: {INTENSITY} for {DURATION:g}s -> {resp.status_code} ({ms:.0f} ms)")
