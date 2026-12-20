"""Free-tier Google Routes API poller for SG-JB car AND motorcycle crossing ETAs.

Stays strictly under BOTH Google Maps Platform free allowances AND the
project's 150/day Google Cloud hard quota lock:
  - Car (DRIVE + TRAFFIC_AWARE, Compute Routes Pro = 5,000 free/mo):
      40 min peak (07:00-21:59 SGT) / 90 min off-peak (22:00-06:59 SGT)
      -> ~28 polls/route/day * 4 routes = ~112/day (~3,472/mo max)
      Hard cap: 4,800/mo
  - Bike (TWO_WHEELER + TRAFFIC_AWARE, Compute Routes Enterprise = 1,000 free/mo):
      120 min peak (07:00-22:59 SGT) / 360 min off-peak (23:00-06:59 SGT)
      -> ~7-8 polls/route/day * 4 routes = ~28/day (~868/mo max)
      Hard cap: 900/mo
  - Combined: ~140/day (< 150/day Google Cloud quota lock = $0.00/mo guaranteed)

If GOOGLE_MAPS_API_KEY is not configured, prints a notice and exits 0 cleanly.
"""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_PATH = ROOT / "data" / "crossing-eta.json"
ROUTES_API_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
FIELD_MASK = "routes.duration,routes.staticDuration,routes.distanceMeters"
MONTHLY_CAP = 4800
BIKE_MONTHLY_CAP = 900
PEAK_INTERVAL_MIN = 40
OFFPEAK_INTERVAL_MIN = 90
BIKE_PEAK_INTERVAL_MIN = 120
BIKE_OFFPEAK_INTERVAL_MIN = 360
SGT = timezone(timedelta(hours=8))

# Expressways / checkpoint approaches -> JB / Sultan Abu Bakar CIQ
ROUTES = {
    "woodlands_to_jb": ((1.4307, 103.7700), (1.4622, 103.7654)),
    "woodlands_to_sg": ((1.4622, 103.7654), (1.4307, 103.7700)),
    "tuas_to_jb": ((1.3408, 103.6435), (1.3770, 103.5991)),
    "tuas_to_sg": ((1.3660, 103.6120), (1.3408, 103.6435)),
}


def parse_duration_seconds(value):
    if not isinstance(value, str) or not value.endswith("s"):
        return None
    try:
        return float(value[:-1])
    except ValueError:
        return None


def required_interval_minutes(now_utc, travel_mode="DRIVE"):
    hour_sgt = now_utc.astimezone(SGT).hour
    if travel_mode == "TWO_WHEELER":
        return BIKE_PEAK_INTERVAL_MIN if 7 <= hour_sgt < 23 else BIKE_OFFPEAK_INTERVAL_MIN
    return PEAK_INTERVAL_MIN if 7 <= hour_sgt < 22 else OFFPEAK_INTERVAL_MIN


def load_state(path=OUTPUT_PATH):
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (ValueError, OSError):
            pass
    return {
        "schema": 2,
        "month": None,
        "monthly_calls": 0,
        "monthly_cap": MONTHLY_CAP,
        "bike_monthly_calls": 0,
        "bike_monthly_cap": BIKE_MONTHLY_CAP,
        "last_updated": None,
        "bike_last_updated": None,
        "routes": {},
        "bike_routes": {},
    }


def should_poll(state, now_utc, route_count=len(ROUTES), travel_mode="DRIVE"):
    month = now_utc.strftime("%Y-%m")
    is_bike = travel_mode == "TWO_WHEELER"
    calls_key = "bike_monthly_calls" if is_bike else "monthly_calls"
    last_key = "bike_last_updated" if is_bike else "last_updated"
    cap = BIKE_MONTHLY_CAP if is_bike else MONTHLY_CAP

    used = int(state.get(calls_key) or 0) if state.get("month") == month else 0
    if used + route_count > cap:
        return False, f"monthly cap reached ({used}/{cap})"
    last_ts = state.get(last_key)
    if not last_ts:
        return True, "first run"
    try:
        last_dt = datetime.fromisoformat(str(last_ts).replace("Z", "+00:00"))
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return True, "invalid previous timestamp"
    age_min = (now_utc - last_dt).total_seconds() / 60.0
    needed = required_interval_minutes(now_utc, travel_mode=travel_mode)
    if age_min < needed - 2:
        return False, f"recent poll ({age_min:.0f}m ago < {needed}m interval)"
    return True, f"due ({age_min:.0f}m ago >= {needed}m interval)"


def fetch_route(api_key, origin, destination, travel_mode="DRIVE", session=requests):
    lat1, lng1 = origin
    lat2, lng2 = destination
    payload = {
        "origin": {"location": {"latLng": {"latitude": lat1, "longitude": lng1}}},
        "destination": {"location": {"latLng": {"latitude": lat2, "longitude": lng2}}},
        "travelMode": travel_mode,
        "routingPreference": "TRAFFIC_AWARE",
    }
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": FIELD_MASK,
    }
    resp = session.post(ROUTES_API_URL, json=payload, headers=headers, timeout=15)
    resp.raise_for_status()
    routes = (resp.json() or {}).get("routes") or []
    if not routes:
        return None
    r0 = routes[0]
    dur_s = parse_duration_seconds(r0.get("duration"))
    static_s = parse_duration_seconds(r0.get("staticDuration"))
    dist_m = r0.get("distanceMeters")
    if dur_s is None:
        return None
    return {
        "minutes": round(dur_s / 60.0),
        "static_minutes": round(static_s / 60.0) if static_s is not None else None,
        "distance_km": round(float(dist_m) / 1000.0, 1) if isinstance(dist_m, (int, float)) else None,
    }


def _poll_mode(state, key, now, now_iso, travel_mode, session):
    is_bike = travel_mode == "TWO_WHEELER"
    calls_key = "bike_monthly_calls" if is_bike else "monthly_calls"
    last_key = "bike_last_updated" if is_bike else "last_updated"
    routes_key = "bike_routes" if is_bike else "routes"
    cap = BIKE_MONTHLY_CAP if is_bike else MONTHLY_CAP
    label = "bike" if is_bike else "car"

    ok, reason = should_poll(state, now, travel_mode=travel_mode)
    if not ok:
        print(f"Skipping Google Routes {label} ETA poll: {reason}.")
        return False

    updated = {}
    calls_made = 0
    for route_id, (origin, dest) in ROUTES.items():
        calls_made += 1
        try:
            res = fetch_route(key, origin, dest, travel_mode=travel_mode, session=session)
            if res:
                res["updated_at"] = now_iso
                updated[route_id] = res
        except Exception as exc:
            print(f"Warning: {label} {route_id} fetch failed ({type(exc).__name__}): {exc}")

    state[calls_key] = int(state.get(calls_key) or 0) + calls_made
    if updated:
        state.setdefault(routes_key, {}).update(updated)
        state[last_key] = now_iso
    print(
        f"Updated {len(updated)}/{len(ROUTES)} {label} ETA routes "
        f"(monthly calls: {state[calls_key]}/{cap})."
    )
    return True


def run(api_key=None, path=OUTPUT_PATH, now_utc=None, session=requests):
    key = (api_key if api_key is not None else os.environ.get("GOOGLE_MAPS_API_KEY", "")).strip()
    if not key:
        print("GOOGLE_MAPS_API_KEY not set — skipping live car/bike ETA poll (free-tier opt-in).")
        return 0
    now = now_utc or datetime.now(timezone.utc)
    state = load_state(path)
    month = now.strftime("%Y-%m")
    if state.get("month") != month:
        state["month"] = month
        state["monthly_calls"] = 0
        state["bike_monthly_calls"] = 0
    state["schema"] = 2
    state["monthly_cap"] = MONTHLY_CAP
    state["bike_monthly_cap"] = BIKE_MONTHLY_CAP

    now_iso = now.isoformat().replace("+00:00", "Z")
    did_car = _poll_mode(state, key, now, now_iso, "DRIVE", session)
    did_bike = _poll_mode(state, key, now, now_iso, "TWO_WHEELER", session)
    if did_car or did_bike:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
