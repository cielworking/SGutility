import json
import re
import requests
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
OUTPUT_FILE = BASE_DIR / "data" / "checkpoints.json"

API_URL = "https://api.data.gov.sg/v1/transport/traffic-images"

LTA_URL = "https://onemotoring.lta.gov.sg/content/onemotoring/home/driving/traffic_information/traffic-cameras.html"
SGT = timezone(timedelta(hours=8))
LOCATIONS = {
    "2701": [1.447023728, 103.7716543],
    "2702": [1.445554109, 103.7683397],
    "2704": [1.429588536, 103.769311],
    "4703": [1.348697862, 103.6350413],
    "4712": [1.341244001, 103.6439134],
    "4713": [1.347645829, 103.6366955],
}
FRAME = re.compile(r"""src\s*=\s*["'](https://datamall\.lta\.gov\.sg/trafficsmart/images/(\d{4})_\d{4}_(\d{14})_[a-fA-F0-9]+\.jpg)["']""")
IMAGE = re.compile(r"https://(?:images\.data\.gov\.sg|datamall\.lta\.gov\.sg)/[\w./-]+\.jpg")


def merge(frames, camera):
    if not isinstance(camera, dict):
        return
    cid = str(camera.get("camera_id"))
    image = camera.get("image")
    if cid not in LOCATIONS or not isinstance(image, str) or not IMAGE.fullmatch(image):
        return
    try:
        stamp = datetime.fromisoformat(camera.get("timestamp"))
        if stamp.tzinfo is None:
            return
        stamp = stamp.astimezone(SGT)
    except (TypeError, ValueError, OverflowError):
        return
    if cid in frames:
        current = frames[cid]
        if stamp.isoformat() < current["timestamp"]:
            return
        if stamp.isoformat() == current["timestamp"] and not (
            image.startswith("https://images.data.gov.sg/") and current["image"].startswith("https://datamall.lta.gov.sg/")
        ):
            return
    lat, lon = LOCATIONS[cid]
    frames[cid] = dict(camera_id=cid, image=image, timestamp=stamp.isoformat(), latitude=lat, longitude=lon)


def refresh_delayed_frames(frames, now):
    # An otherwise successful upstream response can contain old snapshots.
    cutoff = (now - timedelta(minutes=3)).isoformat()
    if all(frames.get(cid, {}).get("timestamp", "") >= cutoff for cid in ("2701","2702","4703","4713")):
        return
    for url, params in (
        (API_URL, {"date_time": now.strftime("%Y-%m-%dT%H:%M:%S")}),
        (API_URL, {"date_time": (now - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S")}),
    ):
        try:
            response = requests.get(url, params=params, timeout=8, headers={"Cache-Control":"no-cache"})
            response.raise_for_status()
            for cam in response.json()["items"][0]["cameras"]:
                merge(frames, cam)
            if all(frames.get(cid, {}).get("timestamp", "") >= cutoff for cid in ("2701","2702","4703","4713")):
                break
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            print(f"Fallback camera feed unavailable: {url} {type(exc).__name__} {getattr(getattr(exc, 'response', None), 'status_code', '')}")


def main():
    frames = {}
    for url in (LTA_URL, API_URL):
        try:
            response = requests.get(url, timeout=12)
            response.raise_for_status()
            if url == LTA_URL:
                for image, cid, raw in FRAME.findall(response.text):
                    try:
                        stamp = datetime.strptime(raw, "%Y%m%d%H%M%S").replace(tzinfo=SGT)
                    except ValueError:
                        continue
                    merge(frames, dict(camera_id=cid, image=image, timestamp=stamp.isoformat()))
            else:
                for camera in response.json()["items"][0]["cameras"]:
                    merge(frames, camera)
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            print(f"Camera feed failed: {url} ({type(exc).__name__})")

    refresh_delayed_frames(frames, datetime.now(SGT))
    if OUTPUT_FILE.exists():
        previous = json.loads(OUTPUT_FILE.read_text(encoding="utf-8"))
        if not frames and (previous.get("woodlands") or previous.get("tuas")):
            print("No live frames. Keeping previous checkpoint snapshot.")
            return
        for key in ("woodlands", "tuas"):
            for camera in previous.get(key, []):
                merge(frames, camera)
    if not frames:
        raise RuntimeError("No checkpoint cameras available")

    woodlands = [frames[k] for k in LOCATIONS if k.startswith("27") and k in frames]
    tuas = [frames[k] for k in LOCATIONS if k.startswith("47") and k in frames]
    data = {
        "source_name": "LTA OneMotoring",
        "source_url": LTA_URL,
        "last_updated": datetime.now(timezone.utc).isoformat(),
        "woodlands": woodlands,
        "tuas": tuas,
        "note": "Images are from official LTA traffic cameras. Jam level is visually estimated by users."
    }

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)

    with OUTPUT_FILE.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

    print(f"Updated {OUTPUT_FILE}")
    print(f"Woodlands cameras: {len(woodlands)}")
    print(f"Tuas cameras: {len(tuas)}")


if __name__ == "__main__":
    main()
