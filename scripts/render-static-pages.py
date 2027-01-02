import html
import json
import pathlib
import re
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SGT = timezone(timedelta(hours=8), name="SGT")


def load_json(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def parse_number(value):
    if value in (None, "", "N/A"):
        return None
    match = re.search(r"(\d+(?:\.\d+)?)", str(value).replace(",", ""))
    return float(match.group(1)) if match else None


def money(value):
    return f"{chr(36)}{int(value):,}"


def updated_label(value):
    if not value:
        return "Updated —"
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        singapore_time = timezone(timedelta(hours=8))
        parsed = parsed.astimezone(singapore_time)
        hour = int(parsed.strftime("%I"))
        return f"Updated {parsed.day} {parsed.strftime('%b')}, {hour}:{parsed.strftime('%M')} {parsed.strftime('%p').lower()} UTC+08"
    except ValueError:
        return "Updated —"


def freshness_chip(value, href):
    safe_href = html.escape(href, quote=True)
    return (
        '<p class="freshness-chip">'
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></svg>'
        f'<span class="freshness-time">{html.escape(updated_label(value))}</span>'
        f'<a href="{safe_href}" target="_blank" rel="noopener noreferrer">Source</a>'
        "</p>"
    )


def timestamp(value):
    if not value:
        return "Unknown"
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        singapore_time = timezone(timedelta(hours=8), name="SGT")
        return parsed.astimezone(singapore_time).strftime("%d %b %Y, %I:%M %p %Z")
    except ValueError:
        return html.escape(str(value))


def date_only(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        match = re.search(r"\d{4}-\d{2}-\d{2}", str(value))
        return match.group(0) if match else None


def set_camera_preload(filename, image_url):
    path = ROOT / filename
    text = path.read_text(encoding="utf-8")
    if image_url:
        link = f'<link rel="preload" as="image" href="{html.escape(image_url, quote=True)}" fetchpriority="high">'
        block = f"<!-- CAM-PRELOAD:START -->{link}<!-- CAM-PRELOAD:END -->"
    else:
        block = "<!-- CAM-PRELOAD:START --><!-- CAM-PRELOAD:END -->"
    pattern = re.compile(r"<!-- CAM-PRELOAD:START -->.*?<!-- CAM-PRELOAD:END -->", re.DOTALL)
    if pattern.search(text):
        text = pattern.sub(block, text, count=1)
    else:
        text = text.replace(
            '<link rel="stylesheet" href="/style.css',
            block + '\n  <link rel="stylesheet" href="/style.css',
            1,
        )
    path.write_text(text, encoding="utf-8")


def replace_static_block(filename, key, rendered):
    path = ROOT / filename
    source = path.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"<!-- STATIC:{re.escape(key)}:START -->.*?<!-- STATIC:{re.escape(key)}:END -->",
        re.DOTALL,
    )
    replacement = f"<!-- STATIC:{key}:START -->\n{rendered.rstrip()}\n<!-- STATIC:{key}:END -->"
    updated, count = pattern.subn(replacement, source)
    if count != 1:
        raise RuntimeError(f"Expected one {key} static block in {filename}; found {count}.")
    path.write_text(updated, encoding="utf-8")


def outbound_count_notice(loc, key):
    glare_notice = "Count unavailable due to glare"
    if key != "tuas":
        return glare_notice if loc.get("towards_jb_count_reason") == "glare" else ""
    cameras = loc.get("cameras", [])
    cam = next((c for c in cameras if str(c.get("camera_id")) == "4713"), {})
    if loc.get("towards_jb_count_reason") == "glare" or cam.get("count_quality") == "glare":
        # Do not present 4703 as a substitute for the full route count.
        alternate = next((c for c in cameras if str(c.get("camera_id")) == "4703"), {})
        count = alternate.get("towards_jb")
        if alternate.get("count_quality") == "available" and type(count) is int and count > 0:
            try:
                captured, blocked = (
                    datetime.fromisoformat(str(c.get("timestamp")).replace("Z", "+00:00"))
                    for c in (alternate, cam)
                )
                if captured.tzinfo and blocked.tzinfo and captured == blocked:
                    return f"{glare_notice} on Cam 4713. Cam 4703 only: {lane_cue(alternate.get('towards_jb_status') or ('Moderate' if count >= 25 else 'Smooth'), count)} towards JB"
            except ValueError:
                pass
        return glare_notice
    if cam.get("count_quality") == "available":
        return ""
    try:
        source = datetime.fromisoformat(str(cam.get("timestamp")).replace("Z", "+00:00"))
        if source.tzinfo is None:
            source = source.replace(tzinfo=timezone.utc)
        hour = source.astimezone(SGT).hour
        return "Nighttime count not verified" if hour >= 19 or hour < 7 else ""
    except ValueError:
        return "Count unavailable: no verified camera frame"


def woodlands_inbound_text(loc):
    count = loc.get("towards_sg")
    if type(count) is not int or count < 0:
        return "Reading unavailable"
    status = loc.get("towards_sg_status") or "Unknown"
    estimate = lane_cue(status, count)
    return f"{status} ({estimate})" if estimate else status


def rough_count(value):
    if type(value) is not int or not 0 <= value < 2**53:
        return ""
    if value == 0:
        return "0"
    if value < 10:
        return "<10"
    if value < 20:
        return "~10+"
    if value < 100:
        return f"~{(value // 10) * 10}+"
    return f"~{(value // 20) * 20}+"


def lane_cue(status, count):
    if type(count) is not int or not 0 <= count < 2**53:
        return ""
    bucket = rough_count(count)
    if status == "Smooth":
        return "Clear · 0" if count == 0 else f"Light · {bucket}"
    if status == "Moderate":
        return f"Building up · {bucket}"
    if status == "Heavy":
        return f"Long queue · {bucket}"
    return ""


def flow_cue(status):
    return {"Smooth": "Light flow", "Moderate": "Building up", "Heavy": "Long queue"}.get(status, "")


def lane_estimate(loc, key):
    return html.escape(lane_cue(loc.get(key + "_status"), loc.get(key)) or "—")


def lane_rows(cam):
    rows = []
    reason = {"glare": "Check photo", "contraflow": "Check photo"}.get(cam.get("count_quality"))
    reason_status = {"glare": "Glare", "contraflow": "Contraflow"}.get(cam.get("count_quality"))
    try:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(cam["timestamp"].replace("Z", "+00:00"))
        if not 0 <= age.total_seconds() < 1800:
            return []
    except (KeyError, AttributeError, ValueError, TypeError):
        return []
    for key, direction in (("towards_jb", "To JB"), ("towards_sg", "To SG")):
        if key + "_status" not in cam:
            continue
        state = cam.get(key + "_status")
        cue = lane_cue(state, cam.get(key)) if not reason else ""
        if not cue:
            if state == "Queue likely":
                cue = "Headlights seen"
            elif reason_status:
                state = reason_status
                cue = reason
            else:
                state = "Uncertain"
                cue = "Check photo"
        rows.append(f'<span class="lane-row lane-flow"><span>{direction}</span>'
                    f'<strong data-status="{state}">{state}</strong><span class="lane-cue">{html.escape(cue)}</span></span>')
        # Only show a dedicated Bikes row when there is a real reading (avoid "Uncertain · Limited view" clutter).
        bike_state = cam.get(key + "_bike_status")
        bike_cue = flow_cue(bike_state) if not reason else ""
        if bike_cue:
            rows.append(f'<span class="lane-row lane-flow"><span>{direction} · Bikes</span>'
                        f'<strong data-status="{bike_state}">{bike_state}</strong><span class="lane-cue">{html.escape(bike_cue)}</span></span>')
    return rows


def analyzed_frame_label(loc):
    frames = []
    for cam in loc.get("cameras", []):
        label = updated_label(cam.get("timestamp")).removeprefix("Updated ")
        if cam.get("camera_id") and label not in ("—", "-"):
            frames.append((cam["camera_id"], cam["timestamp"], label))
    if not frames:
        return "Analyzed frame time unavailable"
    if len({stamp for _, stamp, _ in frames}) == 1:
        return f"Frame captured: {frames[0][2]}"
    return "Frames captured: " + " · ".join(f"Cam {cam} {label}" for cam, _, label in frames)


def saved_lanes(group):
    lines = []
    for cam in group.get("cameras", []):
        stamp = short_clock_sgt(cam.get("timestamp"))
        clock = "Time unavailable" if stamp == "recently" else f"{stamp} SGT"
        label = html.escape(str(cam.get("label") or ""))
        camera = "Camera " + html.escape(str(cam.get("camera_id", "")))
        name = f'<strong>{label}</strong> <span class="lane-meta">{camera}</span>' if label else f"<strong>{camera}</strong>"
        rows = lane_rows(cam)
        lines.append(f'<span class="lane-camera"><span class="lane-name">{name}</span>'
                     f'<span class="lane-meta">{clock}</span>{"".join(rows) or "No reading"}</span>')
    if not lines:
        return "Traffic readings unavailable"
    return '<strong>Last recorded traffic</strong><span class="lane-cameras">' + "".join(lines) + "</span>"


def traffic_level(count, low_max=35, med_max=75):
    if type(count) is not int or count < 0:
        return "Unavailable"
    if count <= low_max:
        return "Low"
    if count <= med_max:
        return "Medium"
    return "Heavy"


def busiest_level(*levels):
    order = {"Low": 0, "Medium": 1, "Heavy": 2}
    valid = [lv for lv in levels if lv in order]
    return max(valid, key=lambda lv: order[lv]) if valid else "Unavailable"


def matched_traffic(traffic, photos, now):
    """Keep each crossing independent when the camera job outruns inference."""
    output = dict(traffic)
    for key, ids in (("woodlands", ("2701", "2702")), ("tuas", ("4703", "4713"))):
        frames = {c["camera_id"]: c.get("timestamp") for c in photos.get(key, [])}
        rows = {c["camera_id"]: c for c in (traffic.get(key) or {}).get("cameras", [])}
        times = []
        for cid in ids:
            row = rows.get(cid) or {}
            directions = ("towards_jb",) if cid == "4713" else ("towards_jb", "towards_sg")
            try:
                ts = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
                photo = datetime.fromisoformat(frames[cid].replace("Z", "+00:00"))
                if row.get("count_quality") != "available" or ts != photo or not 0 <= (now-ts).total_seconds() < 600:
                    break
                if not all(row["density"][d]["level"] in ("Low","Medium","Heavy") for d in directions):
                    break
                times.append(ts)
            except (KeyError, ValueError, TypeError, AttributeError):
                break
        if len(times) != 2 or (max(times)-min(times)).total_seconds() > 60:
            output[key] = {"cameras": [], "pending": True}
    return output


def summarize_group(loc):
    cams = (loc or {}).get("cameras") or []
    ok_cams = [c for c in cams if isinstance(c.get("counts"), dict)]
    if isinstance(loc.get("towards_jb"), int) and isinstance(loc.get("towards_sg"), int):
        jb = loc["towards_jb"]
        sg = loc["towards_sg"]
    elif ok_cams:
        jb = sum(int(c.get("towards_jb") or 0) for c in ok_cams if isinstance(c.get("towards_jb"), int))
        sg = sum(int(c.get("towards_sg") or 0) for c in ok_cams if isinstance(c.get("towards_sg"), int))
    else:
        jb = sg = None
    counts = loc.get("counts") if isinstance(loc.get("counts"), dict) else None
    if not counts and ok_cams:
        counts = {k: sum(int(c["counts"].get(k) or 0) for c in ok_cams) for k in ("car", "motorcycle", "bus", "truck")}
    if counts:
        vehicles = int(counts.get("car") or 0) + int(counts.get("bus") or 0) + int(counts.get("truck") or 0)
        bikes = int(counts.get("motorcycle") or 0)
        total = vehicles + bikes
    elif jb is not None and sg is not None:
        vehicles = jb + sg
        bikes = None
        total = jb + sg
    else:
        vehicles = bikes = total = None
    jb_level = busiest_level(*(c.get("density", {}).get("towards_jb", {}).get("level") for c in cams))
    sg_level = busiest_level(*(c.get("density", {}).get("towards_sg", {}).get("level") for c in cams))
    level = busiest_level(jb_level, sg_level)
    return dict(jb=jb, sg=sg, jb_level=jb_level, sg_level=sg_level, vehicles=vehicles, bikes=bikes, total=total, level=level)


ROUTE_MAP_URLS = {
    "woodlands": {
        "car": "https://www.google.com/maps/dir/?api=1&origin=1.4307,103.7700&destination=1.4622,103.7654&travelmode=driving",
        "bike": "https://www.google.com/maps/dir/?api=1&origin=1.4307,103.7700&destination=1.4622,103.7654&travelmode=two-wheeler",
    },
    "tuas": {
        "car": "https://www.google.com/maps/dir/?api=1&origin=1.3408,103.6435&destination=1.3770,103.5991&travelmode=driving",
        "bike": "https://www.google.com/maps/dir/?api=1&origin=1.3408,103.6435&destination=1.3770,103.5991&travelmode=two-wheeler",
    },
}


def compute_direction_trends(history, location_key, current_jb, current_sg, current_ts=None):
    """Compare current direction counts against the previous snapshot (5-90 min earlier)."""
    empty = {"jb": None, "sg": None}
    if not history or not isinstance(history, dict):
        return empty
    snaps = history.get("snapshots") or []
    if not snaps or current_jb is None or current_sg is None:
        return empty
    jb_key = f"{location_key}_to_jb"
    sg_key = f"{location_key}_to_sg"

    def parse_iso(val):
        if not val:
            return None
        try:
            dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone(timedelta(hours=8)))
        except ValueError:
            return None

    ref_dt = parse_iso(current_ts) or parse_iso(snaps[-1].get("timestamp_sgt"))
    if not ref_dt:
        return empty
    prev = None
    for snap in reversed(snaps):
        dt = parse_iso(snap.get("timestamp_sgt"))
        if not dt:
            continue
        age_min = (ref_dt - dt).total_seconds() / 60.0
        if age_min < 5:
            continue
        if age_min > 90:
            break
        if isinstance(snap.get(jb_key), (int, float)) and isinstance(snap.get(sg_key), (int, float)):
            prev = snap
            break
    if not prev:
        return empty

    def trend_obj(now_val, old_val):
        diff = int(now_val) - int(old_val)
        if diff >= 10:
            return {"dir": "up", "symbol": "↑", "label": "Building", "diff": diff}
        if diff <= -10:
            return {"dir": "down", "symbol": "↓", "label": "Easing", "diff": diff}
        return {"dir": "flat", "symbol": "→", "label": "Steady", "diff": diff}

    return {"jb": trend_obj(current_jb, prev[jb_key]), "sg": trend_obj(current_sg, prev[sg_key])}


def density_trend(loc, direction):
    changes = [cam["density"][direction].get("change_pp") for cam in loc.get("cameras", [])
               if direction in cam.get("density", {})]
    if not changes or not all(isinstance(value, (float, int)) for value in changes):
        return ""
    delta = sum(changes) / len(changes)
    state, symbol, label = ("flat", "→", "Similar road occupancy")
    if delta > 5:
        state, symbol, label = ("up", "↑", "More road occupied")
    elif delta < -5:
        state, symbol, label = ("down", "↓", "Less road occupied")
    title = label + " since previous scan"
    return f'<span class="ai-trend is-{state}" title="{title}" aria-label="{title}">{symbol}</span>'


WEATHER_CORRIDORS = {
    "woodlands": {
        "label": "BKE → Woodlands",
        "areas": ["Mandai", "Sungei Kadut", "Woodlands", "Sembawang"],
    },
    "tuas": {
        "label": "AYE → Tuas",
        "areas": ["Jurong West", "Boon Lay", "Pioneer", "Tuas"],
    },
}


def rain_intensity_label(mm):
    if mm >= 3.0:
        return "Heavy downpour"
    if mm >= 1.2:
        return "Heavy rain"
    if mm >= 0.4:
        return "Light rain"
    return "Light drizzle"


def _short_window_label(valid_period):
    if not isinstance(valid_period, dict):
        return ""
    end_iso = valid_period.get("end")
    start_iso = valid_period.get("start")
    end_clk = short_clock_sgt(end_iso) if end_iso else ""
    start_clk = short_clock_sgt(start_iso) if start_iso else ""
    if end_clk == "recently":
        end_clk = ""
    if start_clk == "recently":
        start_clk = ""
    if start_clk and end_clk:
        return f"{start_clk}–{end_clk}"
    if end_clk:
        return f"until {end_clk}"
    return ""


def _panel_weather_info(weather, location_key):
    cfg = WEATHER_CORRIDORS.get(location_key) or {"label": "Checkpoint", "areas": []}
    rain_data = ((weather or {}).get("sg_rain") or {}).get("data") or {}
    forecasts = rain_data.get("forecasts") or []
    by_area = {f.get("area"): str(f.get("forecast") or "").strip() for f in forecasts if f.get("area")}
    window_txt = _short_window_label(rain_data.get("valid_period"))
    rain_areas = [a for a in cfg["areas"] if any(w in by_area.get(a, "").lower() for w in ("rain", "shower", "drizzle", "thundery"))]
    primary_fc = by_area.get("Woodlands" if location_key == "woodlands" else "Tuas", "")
    fc_lower = primary_fc.lower()
    if rain_areas:
        if any(w in by_area.get(a, "").lower() for a in rain_areas for w in ("thundery", "heavy")):
            pill_cls = "is-forecast"
            end_only = window_txt.split("–")[-1] if "–" in window_txt else window_txt
            pill_text = f"Showers till {end_only}" if end_only else "Showers expected"
        else:
            pill_cls = "is-forecast"
            pill_text = f"{primary_fc or 'Light showers'}"
        if len(rain_areas) == len(cfg["areas"]):
            where_txt = f"{cfg['areas'][0]} → {cfg['areas'][-1]}"
        else:
            where_txt = ", ".join(rain_areas)
        fc_name = primary_fc if any(w in fc_lower for w in ("rain", "shower", "drizzle", "thundery")) else "Showers"
        when_part = f" ({window_txt})" if window_txt else ""
        note_text = f"{fc_name} expected: {where_txt}{when_part}"
    elif primary_fc:
        pill_cls = "is-dry"
        pill_text = f"No rain · {primary_fc}"
        when_part = f" (until {window_txt.split('–')[-1]})" if window_txt else ""
        note_text = f"Dry along {cfg['label']} · {primary_fc}{when_part}"
    else:
        pill_cls = "is-dry"
        pill_text = "Weather updating"
        note_text = ""
    return {"cls": pill_cls, "pill_text": pill_text, "note_text": note_text}


def panel_weather_pill_html(weather, location_key):
    info = _panel_weather_info(weather, location_key)
    cls = info["cls"]
    icon = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="13" height="13" viewBox="0 0 24 24" '
        'fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
        'stroke-linejoin="round" aria-hidden="true">'
        '<path d="M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242"/>'
        '<path d="M8 19v1"/><path d="M8 14v1"/><path d="M16 19v1"/><path d="M16 14v1"/>'
        '<path d="M12 21v1"/><path d="M12 16v1"/></svg>'
        if cls == "is-forecast"
        else '<svg xmlns="http://www.w3.org/2000/svg" width="13" height="13" viewBox="0 0 24 24" '
        'fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
        'stroke-linejoin="round" aria-hidden="true">'
        '<path d="M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z"/></svg>'
    )
    return (
        f'<span class="ai-rain-pill {cls}" data-panel-weather="{html.escape(location_key, quote=True)}">'
        f'{icon}<span>{html.escape(info["pill_text"])}</span></span>'
    )


def panel_weather_note_html(weather, location_key):
    info = _panel_weather_info(weather, location_key)
    if not info["note_text"]:
        return ""
    return (
        f'<p class="ai-weather-note" data-panel-weather-note="{html.escape(location_key, quote=True)}">'
        f'<span>{html.escape(info["note_text"])}</span> '
        f'<a href="/weather/">Rain map →</a>'
        f'</p>'
    )


def _panel_eta_pill_html(routes_map, location_key, max_age_min, title_text, data_attr, now_utc=None):
    routes = routes_map or {}
    jb_item = routes.get(f"{location_key}_to_jb")
    sg_item = routes.get(f"{location_key}_to_sg")
    if not jb_item and not sg_item:
        return ""
    ref = now_utc or datetime.now(timezone.utc)

    def fresh_min(item):
        if not isinstance(item, dict) or not isinstance(item.get("minutes"), (int, float)):
            return None
        ts = item.get("updated_at")
        if not ts:
            return None
        try:
            dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            age_min = (ref - dt).total_seconds() / 60.0
            if age_min > max_age_min:
                return None
        except ValueError:
            return None
        return int(round(item["minutes"]))

    jb_m = fresh_min(jb_item)
    sg_m = fresh_min(sg_item)
    if jb_m is None and sg_m is None:
        return ""
    parts = []
    if jb_m is not None:
        parts.append(f"~{jb_m}m JB")
    if sg_m is not None:
        parts.append(f"~{sg_m}m SG")
    return (
        f'<span class="ai-live-eta-pill" {data_attr}="{html.escape(location_key, quote=True)}" '
        f'title="{html.escape(title_text, quote=True)}">{" · ".join(parts)}</span>'
    )


def panel_car_eta_pill_html(crossing_eta, location_key, now_utc=None):
    return _panel_eta_pill_html(
        (crossing_eta or {}).get("routes"),
        location_key,
        max_age_min=150,
        title_text="Google live car estimate (road + approach)",
        data_attr="data-panel-eta",
        now_utc=now_utc,
    )


def panel_bike_status_pill_html(loc, location_key):
    cams = (loc or {}).get("cameras") or []
    target_id = "2702" if location_key == "woodlands" else "4713"
    cam = next((c for c in cams if str(c.get("camera_id")) == target_id and isinstance(c.get("counts"), dict)), None)
    if location_key == "woodlands" and cam:
        bikes = int(cam["counts"].get("motorcycle") or 0)
        if bikes >= 75:
            slug, text = "is-heavy", "Heavy bike queue"
        elif bikes >= 25:
            slug, text = "is-medium", "Building up"
        else:
            slug, text = "is-low", "Light flow"
        title = f"Based on live Cam 2702 motorcycle viaduct (~{bikes} bikes)"
    elif location_key == "tuas" and cams:
        bikes = sum(int((c.get("counts") or {}).get("motorcycle") or 0) for c in cams if isinstance(c.get("counts"), dict))
        if bikes >= 30:
            slug, text = "is-heavy", "Heavy bike queue"
        elif bikes >= 12:
            slug, text = "is-medium", "Building up"
        else:
            slug, text = "is-low", "Light flow"
        title = f"Based on live Tuas camera motorcycle count (~{bikes} bikes)"
    else:
        return (
            f'<span class="ai-live-eta-pill is-updating" data-panel-bike-eta="{html.escape(location_key, quote=True)}">'
            f'Check photo</span>'
        )
    return (
        f'<span class="ai-status-pill {slug}" data-panel-bike-eta="{html.escape(location_key, quote=True)}" '
        f'title="{html.escape(title, quote=True)}">{html.escape(text)}</span>'
    )


def panel_actions_html(location_key, weather=None, crossing_eta=None, loc=None):
    rain_pill = panel_weather_pill_html(weather, location_key)
    car_eta_pill = panel_car_eta_pill_html(crossing_eta, location_key) or (
        f'<span class="ai-live-eta-pill is-updating" data-panel-eta="{html.escape(location_key, quote=True)}">Updating</span>'
    )
    bike_status_pill = panel_bike_status_pill_html(loc, location_key)
    loc_esc = html.escape(location_key, quote=True)
    return (
        f'<div class="ai-panel-actions" data-eta-mode="car" data-eta-panel="{loc_esc}">'
        f'{rain_pill}'
        f'<div class="ai-mode-group">'
        f'<span class="ai-mode-toggle" role="group" aria-label="Travel mode">'
        f'<button type="button" class="ai-mode-btn is-active" data-eta-switch="car" aria-pressed="true">Car</button>'
        f'<button type="button" class="ai-mode-btn" data-eta-switch="bike" aria-pressed="false">Bike</button>'
        f'</span>'
        f'<span class="ai-mode-view ai-mode-car">{car_eta_pill}</span>'
        f'<span class="ai-mode-view ai-mode-bike" hidden>{bike_status_pill}</span>'
        f'</div>'
        f'</div>'
    )


def simple_summary_html(loc, title, actions_html=""):
    s = summarize_group(loc)
    if s["total"] is None:
        return (
            f'<div class="ai-traffic-head"><div><strong>{html.escape(title)}</strong>'
            f' <span class="ai-status-pill">Updating</span></div>{actions_html}</div>'
            f'<p class="ai-traffic-disclaimer">Waiting for next camera scan.</p>'
        )
    jb_txt = html.escape(rough_count(s["jb"]) if s["jb"] is not None else "—")
    sg_txt = html.escape(rough_count(s["sg"]) if s["sg"] is not None else "—")
    jb_slug = s["jb_level"].lower() if s["jb_level"] != "Unavailable" else "unknown"
    sg_slug = s["sg_level"].lower() if s["sg_level"] != "Unavailable" else "unknown"
    jb_pill = f'<span class="ai-status-pill is-{jb_slug}">{s["jb_level"]}</span>' if s["jb_level"] != "Unavailable" else ""
    sg_pill = f'<span class="ai-status-pill is-{sg_slug}">{s["sg_level"]}</span>' if s["sg_level"] != "Unavailable" else ""
    jb_trend = density_trend(loc, "towards_jb")
    sg_trend = density_trend(loc, "towards_sg")
    raw_stamp = next((c.get("timestamp") for c in (loc.get("cameras") or []) if c.get("timestamp")), None)
    stamp = short_clock_sgt(raw_stamp)
    clock = f"{stamp} SGT" if stamp != "recently" else "recently"
    next_txt = ""
    if raw_stamp:
        try:
            dt = datetime.fromisoformat(str(raw_stamp).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            next_ts = (int((dt.timestamp() + 1) // 300) + 1) * 300
            next_clk = short_clock_sgt(datetime.fromtimestamp(next_ts, tz=timezone.utc).isoformat())
            if next_clk != "recently":
                next_txt = f" · Next scan ~{html.escape(next_clk)} SGT"
        except ValueError:
            pass
    return (
        f'<div class="ai-traffic-head">'
        f'<div><strong>{html.escape(title)}</strong> <span class="ai-traffic-time">· AI {html.escape(clock)}{next_txt}</span></div>'
        f'{actions_html}'
        f'</div>'
        f'<div class="ai-traffic-stats ai-dir-stats">'
        f'<span class="ai-dir-item"><strong>Towards JB</strong> {jb_pill} <span class="ai-dir-count">{jb_txt}</span>{jb_trend}</span>'
        f'<span class="ai-dir-item"><strong>Towards SG</strong> {sg_pill} <span class="ai-dir-count">{sg_txt}</span>{sg_trend}</span>'
        f'</div>'
    )


def render_checkpoint_ai(traffic, location_key, weather=None, history=None, crossing_eta=None):
    if not traffic or location_key not in traffic:
        return ""
    loc = traffic.get(location_key) or {}
    title = "Woodlands Checkpoint" if location_key == "woodlands" else "Tuas Checkpoint"
    s = summarize_group(loc)
    actions = "" if loc.get("pending") else panel_actions_html(location_key, weather=weather, crossing_eta=crossing_eta, loc=loc)
    weather_note = panel_weather_note_html(weather, location_key)
    return (
        f'<div class="ai-traffic-panel" data-checkpoint-ai="{html.escape(location_key, quote=True)}">'
        f'{simple_summary_html(loc, title, actions_html=actions)}'
        f'{weather_note}'
        f'<p class="ai-traffic-disclaimer">Ratings reflect visible road density. Counts cover both cameras and do not measure waiting time.</p>'
        f'</div>'
    )


def short_clock_sgt(value):
    if not value:
        return "recently"
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        singapore_time = timezone(timedelta(hours=8))
        parsed = parsed.astimezone(singapore_time)
        hour = int(parsed.strftime("%I"))
        return f"{hour}:{parsed.strftime('%M')} {parsed.strftime('%p').lower()}"
    except ValueError:
        return "recently"


def psi_band(val):
    if not isinstance(val, (int, float)):
        return "—"
    if val <= 50:
        return "Good"
    if val <= 100:
        return "Moderate"
    if val <= 200:
        return "Unhealthy"
    return "Very Unhealthy"


def pm25_band(val):
    if not isinstance(val, (int, float)):
        return "—"
    if val <= 55:
        return "Normal"
    if val <= 150:
        return "Elevated"
    return "High"


def render_travel_briefing(checkpoints, traffic, weather):
    sg_rain = ((weather or {}).get("sg_rain") or {}).get("data") or {}
    forecasts = {
        str(r.get("area") or ""): str(r.get("forecast") or "Cloudy").lower()
        for r in (sg_rain.get("forecasts") or [])
    }
    sg_psi = (((weather or {}).get("sg_psi") or {}).get("data") or {})
    psi_readings = (sg_psi.get("readings") or {}).get("psi_twenty_four_hourly") or {}
    sg_pm25 = (((weather or {}).get("sg_pm25") or {}).get("data") or {})
    pm25_readings = (sg_pm25.get("readings") or {}).get("pm25_one_hourly") or {}
    air_time = short_clock_sgt(sg_psi.get("timestamp") or sg_pm25.get("timestamp"))

    now_sgt = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    holiday_windows = [
        ("2027-01-04", 'ICA expects heavy traffic at Woodlands and Tuas over Christmas and New Year, 24 Dec 2026–4 Jan 2027. Check live conditions before leaving. <a href="/guides/causeway-year-end-school-holidays.html">Holiday peaks →</a>'),
        ("2027-02-15", 'Chinese New Year: 6–7 Feb 2027; 8 Feb is a public holiday if Sunday is your rest day. Check official checkpoint advisories closer to the date. <a href="/guides/cny-2027-causeway-jb-traffic.html">CNY 2027 peaks →</a>'),
        ("2027-03-22", 'March school holidays &amp; Hari Raya Puasa (13–21 Mar 2027): expect heavy SG → JB queues on Friday 12 March and return congestion Sunday evenings. <a href="/guides/singapore-public-holidays-2027-long-weekends.html">2027 holiday calendar →</a>'),
        ("2027-05-03", 'Good Friday (26 Mar) &amp; Labour Day (1 May 2027) long weekends: cross before 6:30 am or after 10:30 pm on long-weekend Fridays to avoid peak Causeway queues. <a href="/guides/singapore-public-holidays-2027-long-weekends.html">Long weekends →</a>'),
        ("2027-06-28", 'Vesak Day &amp; June school holidays (29 May – 27 Jun 2027): family road trips peak Friday afternoons and Saturday mornings towards JB, returning Sunday evenings. <a href="/guides/singapore-public-holidays-2027-long-weekends.html">Holiday peaks →</a>'),
        ("2027-09-13", 'National Day (9 Aug) &amp; September school holidays (4–12 Sep 2027): expect elevated weekend and school-break queues at both Woodlands and Tuas. <a href="/guides/singapore-public-holidays-2027-long-weekends.html">Holiday peaks →</a>'),
        ("2027-12-31", 'Deepavali &amp; Year-end school holidays (Nov – Dec 2027): heaviest outbound traffic Friday afternoons and Saturday mornings, returning Sunday evenings. <a href="/guides/causeway-year-end-school-holidays.html">Holiday peaks →</a>'),
    ]
    holiday_html = next((html_str for until, html_str in holiday_windows if now_sgt <= until), holiday_windows[-1][1])

    def build_card(loc_key, title, approach_road, area_name, air_region, air_label, gmaps_url, extra_label, extra_html):
        cams = (checkpoints or {}).get(loc_key) or []
        cam_time = short_clock_sgt(cams[0].get("timestamp") if cams else (checkpoints or {}).get("last_updated"))
        loc_t = (traffic or {}).get(loc_key) or {}
        notice = outbound_count_notice(loc_t, loc_key)
        to_jb, to_sg = lane_estimate(loc_t, "towards_jb"), lane_estimate(loc_t, "towards_sg")
        status = html.escape(str(loc_t.get("status") or "Smooth"))
        jb_st = html.escape(str(loc_t.get("towards_jb_status") or "Smooth"))
        sg_st = html.escape(str(loc_t.get("towards_sg_status") or "Smooth"))
        fc = html.escape(forecasts.get(area_name, "partly cloudy"))
        psi_val = psi_readings.get(air_region)
        pm25_val = pm25_readings.get(air_region)
        psi_str = f"{psi_val} ({psi_band(psi_val)})" if isinstance(psi_val, (int, float)) else "—"
        pm25_str = f"{pm25_val} µg/m³ ({pm25_band(pm25_val)})" if isinstance(pm25_val, (int, float)) else "—"

        if (traffic or {}).get("schema") == 2:
            road_detail = saved_lanes(loc_t)
        elif not loc_t.get("cameras") or loc_t.get("status") == "Unavailable":
            road_detail = "Traffic counts unavailable."
        elif loc_key == "woodlands":
            road_detail = f"Towards JB: {to_jb} ({jb_st}). Towards SG: {html.escape(woodlands_inbound_text(loc_t))}."
        elif notice:
            road_detail = f"Towards JB: {html.escape(notice)}. Towards SG: {to_sg} ({sg_st})."
        else:
            road_detail = f"Traffic ({status}) across {html.escape(approach_road)} - {to_jb} towards JB ({jb_st}) and {to_sg} into Singapore ({sg_st})."
        analyzed = "" if (traffic or {}).get("schema") == 2 else " " + html.escape(analyzed_frame_label(loc_t)) + "."
        return f"""<article class="cp-briefing-card" data-briefing-card="{loc_key}">
          <h3>{html.escape(title)}</h3>
          <ul class="cp-briefing-list">
            <li class="cp-briefing-row">
              <span class="cp-briefing-label">Cameras</span>
              <p class="cp-briefing-val" data-briefing-cam="{loc_key}">Camera photos: {html.escape(cam_time)} SGT (may be newer than the AI frames).</p>
            </li>
            <li class="cp-briefing-row">
              <span class="cp-briefing-label">Expressway &amp; AI Traffic</span>
              <p class="cp-briefing-val" data-briefing-road="{loc_key}">{road_detail}{analyzed} Cameras show road traffic only. <a href="{html.escape(gmaps_url, quote=True)}" target="_blank" rel="noopener noreferrer">Google Maps Live Traffic →</a></p>
            </li>
            <li class="cp-briefing-row">
              <span class="cp-briefing-label">Rain</span>
              <p class="cp-briefing-val" data-briefing-rain="{loc_key}">{html.escape(area_name)}: <span data-rain-gauge="{loc_key}">no rain on the nearest gauge now</span>; next two hours {fc}. <a href="/weather/">Rain map →</a></p>
            </li>
            <li class="cp-briefing-row">
              <span class="cp-briefing-label">Air</span>
              <p class="cp-briefing-val" data-briefing-air="{loc_key}">{html.escape(air_label)}: 24-hour PSI {html.escape(psi_str)}; 1-hour PM2.5 {html.escape(pm25_str)}, NEA at {html.escape(air_time)}. <a href="/singapore/haze/">PSI by region →</a></p>
            </li>
            <li class="cp-briefing-row">
              <span class="cp-briefing-label">Holiday</span>
              <p class="cp-briefing-val" data-briefing-holiday>{holiday_html}</p>
            </li>
            <li class="cp-briefing-row">
              <span class="cp-briefing-label">{html.escape(extra_label)}</span>
              <p class="cp-briefing-val">{extra_html}</p>
            </li>
          </ul>
        </article>"""

    w_card = build_card(
        "woodlands",
        "Woodlands Checkpoint · Causeway",
        " the BKE approach & Causeway",
        "Woodlands",
        "north",
        "North Singapore",
        "https://www.google.com/maps/@1.4485,103.769,15z/data=!5m1!1e1",
        "RTS Link (Feb 2027)",
        'Woodlands North ↔ Bukit Chagar (5-min ride, 6am–12am, S$9 ex-SG / RM9 ex-JB): trials finished Dec 2026; target launch Feb 2027 pending final safety licensing. <a href="/guides/jb-sg-rts-link-guide.html">RTS Link guide →</a> · <a href="/guides/jb-causeway-vep-autopass-tng-checklist.html">VEP &amp; QR checklist →</a>',
    )
    t_card = build_card(
        "tuas",
        "Tuas Checkpoint · Second Link",
        " the AYE approach & Second Link",
        "Tuas",
        "west",
        "West Singapore",
        "https://www.google.com/maps/@1.3475,103.6365,14z/data=!5m1!1e1",
        "Route Comparison",
        'Tuas Second Link connects AYE directly to Gelang Patah CIQ, Iskandar Puteri &amp; Bukit Indah. <a href="/guides/woodlands-vs-tuas-checkpoint.html">Woodlands vs Tuas →</a>',
    )
    return f'<div class="cp-briefing-grid">{w_card}{t_card}</div>'


CAMERA_GUIDES = {
    "2701": ("Causeway", "Look towards the far end of the bridge for queues entering JB."),
    "2702": ("Woodlands BKE", "The right ramp leads to JB. The lanes on the left lead to the BKE."),
    "2704": ("BKE approach", "Check for queues before the exit to Woodlands Checkpoint."),
    "4703": ("Second Link", "Traffic on the upper right heads to Singapore. Cones may mark extra lanes into Singapore."),
    "4713": ("Johor approach", "The right ramp leads to JB. The left ramp leads to the AYE."),
    "4712": ("AYE approach", "Check the approach to Tuas Checkpoint from the AYE."),
}
CHECKPOINT_VIEWS = {"woodlands": ("2701", "2702", "2704"), "tuas": ("4703", "4713", "4712")}


def camera_views(checkpoints, key, traffic, *, preview=False):
    # Keep each slot in the page even when one of the two feeds is missing.
    images = {str(c["camera_id"]): c for c in checkpoints.get(key, [])}
    readings = {str(c["camera_id"]): c for c in ((traffic or {}).get(key) or {}).get("cameras", [])}
    ids = CHECKPOINT_VIEWS[key]
    cards = []
    for cid in ids[:2] if preview else ids:
        label, guide = CAMERA_GUIDES[cid]
        photo = images.get(cid, {})
        src = html.escape(photo.get("image") or "", quote=True)
        stamp = html.escape(photo.get("timestamp") or "", quote=True)
        url = f'src="{src}"' if src else ""
        clock = timestamp(photo.get("timestamp")) if stamp else "Unavailable"
        caption = f"{key.title()} Checkpoint - Camera {cid}"
        priority = 'fetchpriority="high"' if cid == ids[0] and (not preview or key == "woodlands") else 'loading="lazy"'
        estimates = ""
        if cid in ids[:2]:
            cam = readings.get(cid, {})
            rows = lane_rows(cam)
            saved = "Traffic unavailable"
            if rows and cam.get("timestamp"):
                saved = f'Last recorded {timestamp(cam["timestamp"])}'
            estimates = (
                f'<div class="camera-estimates" data-checkpoint-ai="{key}" data-reading-id="{cid}">'
                f'<span class="camera-clock">{saved}</span>{"".join(rows)}</div>'
            )
        else:
            estimates = '<span class="camera-ref-note">Reference camera (visual check only)</span>'
        cards.append(f"""<article class="camera-view">
  <h3>{label} <span>Camera {cid}</span></h3>
  <button class="checkpoint-camera" type="button" data-camera-id="{cid}" aria-label="Enlarge {label} camera {cid}"
          onclick="openImageModal(this.querySelector('img').src, '{caption}', this)"{"" if src else " disabled"}>
    <img {url} alt="{label} traffic" width="1920" height="1069" data-timestamp="{stamp}" {priority} decoding="async">
    <span class="camera-error">Photo unavailable</span>
    <span class="camera-expand-hint" aria-hidden="true"><svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/></svg></span>
  </button>
  <div class="camera-data">
    <span class="camera-photo-time">Photo {clock}</span>
  </div>
</article>""")
    return ('<div class="camera-views">' + "\n".join(cards) + '</div>'
            '<p class="camera-footnote">Photos from LTA OneMotoring / data.gov.sg. Times in SGT.</p>')


def render_travel_advisor(traffic, weather=None):
    if not traffic or "woodlands" not in traffic or "tuas" not in traffic:
        return '<p class="loading-state">Comparing Woodlands &amp; Tuas traffic…</p>'
    w = traffic["woodlands"]
    t = traffic["tuas"]
    ws = summarize_group(w)
    ts = summarize_group(t)
    sg_rain = ((weather or {}).get("sg_rain") or {}).get("data") or {}
    forecasts = {
        str(r.get("area") or ""): str(r.get("forecast") or "Partly Cloudy").lower()
        for r in (sg_rain.get("forecasts") or [])
    }
    sg_psi = (((weather or {}).get("sg_psi") or {}).get("data") or {})
    psi_readings = (sg_psi.get("readings") or {}).get("psi_twenty_four_hourly") or {}
    w_fc = html.escape(forecasts.get("Woodlands", "partly cloudy"))
    t_fc = html.escape(forecasts.get("Tuas", "partly cloudy"))
    w_psi_val = psi_readings.get("north")
    t_psi_val = psi_readings.get("west")
    w_psi_str = f"PSI {w_psi_val} ({psi_band(w_psi_val)})" if isinstance(w_psi_val, (int, float)) else "PSI Good"
    t_psi_str = f"PSI {t_psi_val} ({psi_band(t_psi_val)})" if isinstance(t_psi_val, (int, float)) else "PSI Good"
    headline = "Compare camera views towards JB"
    w_cls = t_cls = ""
    ranks = {"Low": 0, "Medium": 1, "Heavy": 2}
    scan_times = [datetime.fromisoformat(c["timestamp"].replace("Z", "+00:00"))
                  for group in (w, t) for c in group.get("cameras", []) if c.get("density")]
    if (len(scan_times) == 4 and (max(scan_times) - min(scan_times)).total_seconds() <= 60
            and ws["jb_level"] in ranks and ts["jb_level"] in ranks):
        diff = ranks[ws["jb_level"]] - ranks[ts["jb_level"]]
        if diff:
            headline = "Lower visible density to JB at " + ("Tuas" if diff > 0 else "Woodlands")
            if diff > 0:
                t_cls = " is-recommended"
            else:
                w_cls = " is-recommended"
    return f"""<div class="ai-traffic-head">
      <div>
        <span class="ai-traffic-kicker">Which Crossing Now? · Rough Estimate</span>
        <strong>{html.escape(headline)}</strong>
      </div>
    </div>
    <div class="travel-advisor-grid">
      <div class="travel-route-box{w_cls}">
        {simple_summary_html(w, "Woodlands")}
        <span class="travel-route-weather" data-advisor-weather="woodlands">2hr outlook: {w_fc} · North {html.escape(w_psi_str)}</span>
        <a class="detail-link" href="/woodlands-checkpoint.html">All Woodlands cameras →</a>
      </div>
      <div class="travel-route-box{t_cls}">
        {simple_summary_html(t, "Tuas")}
        <span class="travel-route-weather" data-advisor-weather="tuas">2hr outlook: {t_fc} · West {html.escape(t_psi_str)}</span>
        <a class="detail-link" href="/tuas-checkpoint.html">All Tuas cameras →</a>
      </div>
    </div>
    <p class="ai-traffic-disclaimer">Ratings reflect visible road density. Counts cover both cameras and do not measure waiting time.</p>"""


def render_news_static(news_data):
    items = (news_data or {}).get("headlines") or []
    if not items:
        return '<p class="loading-state">No headlines are currently available.</p>'
    hero_idx = next(
        (i for i, item in enumerate(items[:36]) if str(item.get("image") or "").startswith(("https://", "http://"))),
        -1,
    )
    hero_html = ""
    if hero_idx >= 0:
        hero = items[hero_idx]
        h_cat = str(hero.get("category") or "General")
        h_slug = re.sub(r"[^a-z0-9]+", "-", h_cat.lower()).strip("-") or "general"
        h_pub = f" · {html.escape(str(hero.get('published')))}" if hero.get("published") else ""
        h_sum = f'<p>{html.escape(hero.get("summary") or "")}</p>' if hero.get("summary") else ""
        hero_url = html.escape(str(hero.get("url", "#")), quote=True)
        hero_html = f"""<article class="news-hero-card">
          <a class="news-hero-media" href="{hero_url}" target="_blank" rel="noopener noreferrer nofollow"><img src="{html.escape(str(hero.get("image", "")), quote=True)}" alt="" fetchpriority="high" decoding="async"></a>
          <div class="news-hero-body">
            <a class="news-card-link" href="{hero_url}" target="_blank" rel="noopener noreferrer nofollow">
              <div><span class="news-tag news-{h_slug}">{html.escape(h_cat)}</span></div>
              <h2>{html.escape(str(hero.get("title", "")))}</h2>
              {h_sum}
            </a>
            <div class="news-card-footer"><small>{html.escape(str(hero.get("source", "")))}{h_pub}</small></div>
          </div>
        </article>"""

    cards = []
    for idx, item in enumerate(items[:36]):
        if idx == hero_idx:
            continue
        cat = str(item.get("category") or "General")
        slug = re.sub(r"[^a-z0-9]+", "-", cat.lower()).strip("-") or "general"
        img_url = str(item.get("image") or "")
        img_html = (
            f'<div class="news-thumb-wrap"><img class="news-thumb" src="{html.escape(img_url, quote=True)}" alt="" loading="lazy" decoding="async"></div>'
            if img_url.startswith(("https://", "http://"))
            else ""
        )
        cls_extra = "" if img_url.startswith(("https://", "http://")) else " news-card-textonly"
        summary = item.get("summary") or ""
        summary_html = f'<p class="news-summary">{html.escape(summary)}</p>' if summary else ""
        published = f" · {html.escape(str(item.get('published')))}" if item.get("published") else ""
        item_url = html.escape(str(item.get("url", "#")), quote=True)
        cards.append(
            f"""<article class="news-card-item{cls_extra}">
          <a class="news-card-link" href="{item_url}" target="_blank" rel="noopener noreferrer nofollow">
            {img_html}
            <span class="news-tag news-{slug}">{html.escape(cat)}</span>
            <strong>{html.escape(str(item.get("title", "")))}</strong>
            {summary_html}
          </a>
          <div class="news-card-footer"><small>{html.escape(str(item.get("source", "")))}{published}</small></div>
        </article>"""
        )
    return (
        f'<div class="news-topbar"><span class="news-meta">{len(items)} curated stories · {html.escape(updated_label(news_data.get("last_updated")))}</span></div>'
        + hero_html
        + f'<div class="news-grid">{"".join(cards)}</div>'
    )


def render_news_teaser(news_data, limit=6):
    items = (news_data or {}).get("headlines") or []
    if not items:
        return '<p class="loading-state">No headlines are currently available.</p>'
    cards = []
    for item in items[:limit]:
        cat = str(item.get("category") or "General")
        slug = re.sub(r"[^a-z0-9]+", "-", cat.lower()).strip("-") or "general"
        img_url = str(item.get("image") or "")
        img_html = (
            f'<div class="news-thumb-wrap"><img class="news-thumb" src="{html.escape(img_url, quote=True)}" alt="" loading="lazy" decoding="async"></div>'
            if img_url.startswith(("https://", "http://"))
            else ""
        )
        cls_extra = "" if img_url.startswith(("https://", "http://")) else " news-card-textonly"
        summary = item.get("summary") or ""
        summary_html = f'<p class="news-summary">{html.escape(summary)}</p>' if summary else ""
        published = f" · {html.escape(str(item.get('published')))}" if item.get("published") else ""
        item_url = html.escape(str(item.get("url", "#")), quote=True)
        cards.append(
            f"""<article class="news-card-item{cls_extra}">
          <a class="news-card-link" href="{item_url}" target="_blank" rel="noopener noreferrer nofollow">
            {img_html}
            <span class="news-tag news-{slug}">{html.escape(cat)}</span>
            <strong>{html.escape(str(item.get("title", "")))}</strong>
            {summary_html}
          </a>
          <div class="news-card-footer"><small>{html.escape(str(item.get("source", "")))}{published}</small></div>
        </article>"""
        )
    return (
        f'<div class="news-topbar"><span class="news-meta">Latest {min(limit, len(items))} of {len(items)} Singapore headlines · {html.escape(updated_label(news_data.get("last_updated")))}</span>'
        f'<a class="detail-link" href="/news.html">View all {len(items)} stories →</a></div>'
        + f'<div class="news-grid">{"".join(cards)}</div>'
    )


def render_parking_malls_static(carparks_data):
    carparks = (carparks_data or {}).get("carparks") or []
    if not carparks:
        return ""
    by_name = {str(c.get("name") or "").lower(): c for c in carparks}
    featured_names = [
        "ION Orchard", "Wisma Atria", "Wheelock Place", "Plaza Singapura",
        "Tang Plaza", "111 Somerset", "Suntec City", "Vivocity",
        "Kallang Wave Mall", "Bugis Junction", "Funan", "Great World",
        "Jewel Changi Airport", "Tampines Mall", "Causeway Point", "JEM",
        "NEX", "City Square Mall", "AMK Hub", "Bedok Mall",
    ]
    rows = []
    for target in featured_names:
        cp = by_name.get(target.lower()) or next(
            (c for k, c in by_name.items() if target.lower() in k and c.get("source_type") != "HDB / data.gov.sg"),
            None,
        )
        if not cp:
            continue
        car_r = str(cp.get("car_rate") or "-")
        if len(car_r) > 95:
            car_r = car_r[:92].rsplit(" ", 1)[0] + "…"
        bike_r = str(cp.get("bike_rate") or "Private gantry")
        if cp.get("free_bike"):
            bike_r = "<strong>Free</strong>"
        elif cp.get("no_moto"):
            bike_r = "No public motorcycle parking"
        else:
            bike_r = html.escape(bike_r)
        rows.append(
            f"<tr><td><strong>{html.escape(str(cp.get('name') or target))}</strong></td>"
            f"<td>{html.escape(car_r)}</td><td>{bike_r}</td></tr>"
        )

    free_malls = sorted({str(c.get("name")) for c in carparks if c.get("free_bike") and c.get("source_type") != "HDB / data.gov.sg"})[:16]
    no_moto_malls = sorted({str(c.get("name")) for c in carparks if c.get("no_moto")})[:20]

    free_html = f'<p><strong>Shopping malls &amp; attractions with free motorcycle parking:</strong> {", ".join(html.escape(n) for n in free_malls)}.</p>' if free_malls else ""
    no_moto_html = f'<p><strong>Malls with no public motorcycle parking (use the interactive map above for closest $0.65 HDB bike lots):</strong> {", ".join(html.escape(n) for n in no_moto_malls)}.</p>' if no_moto_malls else ""

    return f"""<h3>Popular Singapore Shopping Mall Car &amp; Motorcycle Parking Rates (2026)</h3>
<p>Commercial mall rates below combine live <strong>LTA OneMotoring</strong>, <strong>Motorist.sg (9% GST)</strong>, and <strong>SG Bike Parking</strong> directories inside our 3,498-carpark database. Use the search bar above for all 1,225 commercial buildings.</p>
<div class="seo-table-wrap">
  <table class="seo-data-table" aria-label="Popular Singapore shopping mall car and motorcycle parking rates">
    <thead><tr><th>Mall / Building</th><th>Weekday Car Rate</th><th>Motorcycle Rate</th></tr></thead>
    <tbody>{"".join(rows)}</tbody>
  </table>
</div>
{free_html}
{no_moto_html}"""


def render_savings_mas(savings):
    tb = (savings or {}).get("tbills") or {}
    latest_t = tb.get("latest") or {}
    recent_t = tb.get("recent") or []
    next_t = tb.get("next_auction") or {}
    ssb = (savings or {}).get("ssb") or {}
    updated = html.escape(updated_label((savings or {}).get("last_updated")))

    t_rows = "".join(
        f'<tr><td><strong>{html.escape(str(r.get("issue_code") or ""))}</strong></td>'
        f'<td>{html.escape(str(r.get("auction_date") or ""))}</td>'
        f'<td><strong>{r.get("cutoff_yield")}%</strong></td>'
        f'<td>{r.get("median_yield")}%</td>'
        f'<td>{r.get("bid_to_cover")}x</td></tr>'
        for r in recent_t[:4]
    )
    next_tbill_note = (
        f'Next 6-Month T-Bill auction: <strong>{html.escape(str(next_t.get("issue_code") or ""))}</strong> on <strong>{html.escape(str(next_t.get("auction_date") or ""))}</strong>.'
        if next_t
        else ""
    )
    ssb_code = html.escape(str(ssb.get("savings_bond_code") or ssb.get("issue_code") or "SSB"))
    ssb_1y = ssb.get("year1_return")
    ssb_5y = ssb.get("year5_return")
    ssb_10y = ssb.get("year10_return")
    ssb_close = html.escape(str(ssb.get("last_day_to_apply") or ""))

    return f"""<p class="section-note">Pulled directly from official Monetary Authority of Singapore (MAS) APIs · {updated}</p>
<div class="pool-summary-strip" style="margin-bottom:14px;">
  <span>Latest 6M T-Bill ({html.escape(str(latest_t.get("issue_code") or "MAS"))}): <strong>{latest_t.get("cutoff_yield", "—")}% p.a.</strong></span>
  <span>Latest SSB ({ssb_code}) Year 1: <strong>{ssb_1y if ssb_1y is not None else "—"}%</strong></span>
  <span>SSB 10-Year Avg: <strong>{ssb_10y if ssb_10y is not None else "—"}%</strong> (Apply by {ssb_close or "check MAS"})</span>
</div>
<div class="seo-table-wrap">
  <table class="seo-data-table" aria-label="Recent MAS 6-month T-Bill auction yields">
    <thead><tr><th>T-Bill Issue</th><th>Auction Date</th><th>Cut-off Yield</th><th>Median Yield</th><th>Bid-to-Cover</th></tr></thead>
    <tbody>{t_rows}</tbody>
  </table>
</div>
<p class="note" style="margin-top:10px;">{next_tbill_note} Current SSB tranche <strong>{ssb_code}</strong> returns <strong>{ssb_1y}%</strong> (Yr 1), <strong>{ssb_5y}%</strong> (5-Yr avg), and <strong>{ssb_10y}%</strong> (10-Yr avg).</p>"""


def render_savings_fd(savings):
    fds = (savings or {}).get("fixed_deposits") or []
    rows = "".join(
        f'<tr><td><a href="{html.escape(str(f.get("url") or "#"), quote=True)}" target="_blank" rel="noopener noreferrer nofollow"><strong>{html.escape(str(f.get("bank") or ""))}</strong></a></td>'
        f'<td><strong>{Number_fmt(f.get("best_rate_pa"))}</strong></td>'
        f'<td>{html.escape(str(f.get("tenor") or ""))}</td>'
        f'<td>${int(f.get("min_deposit") or 0):,}</td>'
        f'<td>{html.escape(str(f.get("conditions") or ""))}</td></tr>'
        for f in fds
    )
    return f"""<div class="seo-table-wrap">
  <table class="seo-data-table" aria-label="Singapore bank SGD fixed deposit rates">
    <thead><tr><th>Bank</th><th>Best Promo Rate</th><th>Tenor</th><th>Min. Deposit</th><th>Key Condition</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>
</div>
<p class="note">Rates fluctuate frequently and typically require fresh funds via mobile/online banking. Verify exact promotional terms on each bank’s official page before depositing.</p>"""


def Number_fmt(v):
    try:
        return f"{float(v):.2f}% p.a."
    except Exception:
        return "—"


def render_petrol_discounts_static(prices, discounts):
    brands_by_name = {
        str(item.get("brand", "")).strip().lower(): item
        for item in (prices or {}).get("brands", [])
    }
    rows = []
    for entry in (discounts or {}).get("discounts", []):
        brand = str(entry.get("brand") or "").strip()
        card = str(entry.get("card") or "").strip()
        pct = entry.get("discount_percent")
        eff_map = entry.get("effective_prices") or {}
        pump = brands_by_name.get(brand.lower(), {})

        def calc(grade):
            if grade in eff_map and eff_map[grade] is not None:
                return float(eff_map[grade])
            base = parse_number(pump.get(grade))
            if base is None or pct is None:
                return None
            return round(base * (1.0 - float(pct) / 100.0), 2)

        n95 = calc("ron95")
        n98 = calc("ron98")
        ndiesel = calc("diesel")
        promo_url = html.escape(str(entry.get("promo_url") or ""), quote=True)
        disc_label = f"Up to {pct:g}%" if pct is not None else "Member Nett"
        rows.append((
            n95 if n95 is not None else 999.0,
            brand,
            card,
            disc_label,
            pump.get("ron95", "N/A"),
            n95,
            n98,
            ndiesel,
            promo_url,
        ))
    rows.sort(key=lambda r: r[0])
    if not rows:
        return ""
    best_95 = rows[0][5]
    trs = []
    for _, brand, card, disc_label, p95, n95, n98, ndiesel, promo_url in rows:
        def fmt(val, highlight=False):
            if val is None:
                return '<td class="na">N/A</td>'
            badge = ' <span class="seo-badge-best">Lowest</span>' if highlight else ""
            return f"<td><strong>${val:.2f}</strong>{badge}</td>"

        card_html = f'<a href="{promo_url}" target="_blank" rel="noopener noreferrer nofollow">{html.escape(card)}</a>' if promo_url else html.escape(card)
        trs.append(
            f"<tr><td><strong>{html.escape(brand)}</strong></td>"
            f"<td>{card_html}</td>"
            f"<td>{html.escape(disc_label)}</td>"
            f"<td>{html.escape(str(p95))}</td>"
            f"{fmt(n95, n95 is not None and n95 == best_95)}"
            f"{fmt(n98)}"
            f"{fmt(ndiesel)}</tr>"
        )
    return f"""<div class="seo-table-wrap">
      <table class="seo-data-table" aria-label="Estimated Singapore net petrol prices after credit card discounts">
        <thead>
          <tr><th>Brand</th><th>Top Card / Tier</th><th>Discount</th><th>95 Pump</th><th>Est. 95 Nett</th><th>Est. 98 Nett</th><th>Est. Diesel Nett</th></tr>
        </thead>
        <tbody>{"".join(trs)}</tbody>
      </table>
    </div>
    <p class="note">Estimated nett SGD/L computed from today’s listed pump prices and maximum headline station + card rebates. Verify minimum spend and monthly caps in our <a href="/petrol-discount-calculator.html">Petrol Discount Calculator</a> or <a href="/guides/best-credit-cards-for-petrol-singapore.html">Best Petrol Credit Cards Singapore guide</a>.</p>"""


def render_speed_cameras_directory(cameras_data):
    cameras = (cameras_data or {}).get("cameras") or []
    if not cameras:
        return ""
    grouped = {}
    for cam in cameras:
        grp = str(cam.get("road_group") or "Other").strip()
        grouped.setdefault(grp, []).append(cam)
    order = ["PIE", "AYE", "CTE", "ECP", "BKE", "SLE", "KJE", "TPE", "MCE", "Arterial"]
    ordered_keys = [k for k in order if k in grouped] + sorted(k for k in grouped if k not in order)
    sections = []
    for grp in ordered_keys:
        items = grouped[grp]
        unique_locs = []
        seen = set()
        for c in items:
            loc = str(c.get("location") or "").strip()
            if loc and loc not in seen:
                seen.add(loc)
                unique_locs.append(loc)
        li_html = "".join(f"<li>{html.escape(loc)}</li>" for loc in unique_locs)
        sections.append(
            f'<div class="seo-road-group"><h3>{html.escape(grp)} ({len(items)} cameras)</h3><ul>{li_html}</ul></div>'
        )
    updated = html.escape(str((cameras_data or {}).get("source_updated_at") or ""))
    return (
        f'<p class="section-note">Full crawlable directory of all <strong>{len(cameras)} official Singapore Police Force (SPF) speed enforcement camera locations</strong> (source dataset updated {updated}), grouped by expressway and arterial road:</p>'
        f'<div class="seo-road-grid">{"".join(sections)}</div>'
    )


def render_home_snapshot(traffic, petrol, coe, bto, weather, pools, cameras_count=100, crossing_eta=None):
    # Cheapest petrol 95 & 98
    cheapest_95 = None
    cheapest_95_brand = ""
    cheapest_98 = None
    for b in (petrol or {}).get("brands", []):
        v95 = parse_number(b.get("ron95"))
        if v95 is not None and (cheapest_95 is None or v95 < cheapest_95):
            cheapest_95 = v95
            cheapest_95_brand = str(b.get("brand") or "")
        v98 = parse_number(b.get("ron98"))
        if v98 is not None and (cheapest_98 is None or v98 < cheapest_98):
            cheapest_98 = v98
    petrol_big = f"${cheapest_95:.2f}/L" if cheapest_95 is not None else "Live rates"
    petrol_meta = (
        f"RON 95 · {html.escape(cheapest_95_brand)}"
        + (f" · RON 98 from ${cheapest_98:.2f}" if cheapest_98 is not None else "")
        if cheapest_95 is not None
        else "Compare Shell, Esso, SPC, Caltex &amp; Sinopec"
    )

    # Latest COE Cat A, B, D
    coe_latest = {item.get("category"): item for item in (coe or {}).get("latest", [])}
    cat_a = coe_latest.get("Category A") or {}
    cat_b = coe_latest.get("Category B") or {}
    cat_d = coe_latest.get("Category D") or {}
    coe_big = money(cat_a.get("premium", 0)) if cat_a else "Latest COE"
    coe_meta = (
        f"Cat A · Cat B {money(cat_b.get('premium', 0))} · Cat D {money(cat_d.get('premium', 0))}"
        if cat_a and cat_b
        else "Latest LTA Cat A–E bidding results"
    )
    coe_round = html.escape(f"{(coe or {}).get('latest_month', '')} {(coe or {}).get('latest_bidding_label', '')}".strip())

    # BTO towns
    towns = sorted({str(p.get("town") or "") for p in (bto or {}).get("projects", []) if p.get("town")})
    bto_count = len((bto or {}).get("projects", []))
    bto_note = f"{bto_count} BTO launches ({html.escape(', '.join(towns[:3]))})" if towns else "Upcoming BTO launches"

    # Weather PSI
    sg_psi = (((weather or {}).get("sg_psi") or {}).get("data") or {}).get("readings", {}).get("psi_twenty_four_hourly") or {}
    psi_vals = [v for v in sg_psi.values() if isinstance(v, (int, float))]
    psi_big = f"PSI {min(psi_vals)}–{max(psi_vals)}" if psi_vals else "Rain Radar"
    psi_meta = f"{psi_band(max(psi_vals))} air · Live SG &amp; MY 2-hr rain map" if psi_vals else "Live NEA rain radar &amp; 24-hr PSI"

    # 4D / TOTO
    four_d = (pools or {}).get("four_d") or {}
    toto = (pools or {}).get("toto") or {}
    fd_first = html.escape(str(four_d.get("first_prize") or "—"))
    fd_date = html.escape(str(four_d.get("draw_date") or ""))
    next_jack = html.escape(str(toto.get("next_jackpot") or "").strip())
    pools_meta = (
        (f"4D 1st ({fd_date})" if fd_date else "4D 1st prize")
        + (f" · TOTO Next: {next_jack}" if next_jack else "")
    )

    # Checkpoints live JB status + optional ETA
    routes = (crossing_eta or {}).get("routes") or {}
    def cp_chip(key):
        loc = (traffic or {}).get(key) or {}
        lv = loc.get("towards_jb_status")
        slug = {"Low": "is-low", "Medium": "is-medium", "Heavy": "is-heavy"}.get(lv, "")
        label = lv if slug else "Check cams"
        eta_item = routes.get(f"{key}_to_jb") or {}
        eta_m = eta_item.get("minutes")
        eta_str = f" · ~{int(round(eta_m))}m" if isinstance(eta_m, (int, float)) and eta_m > 0 else ""
        pill_cls = f"ai-status-pill {slug}" if slug else "ai-status-pill"
        return f'<span class="{pill_cls}" data-density="{key}">{html.escape(label)}</span><span class="home-bento-meta">{eta_str}</span>'

    ic_cam = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/><circle cx="12" cy="13" r="3"/></svg>'
    ic_fuel = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="3" x2="15" y1="22" y2="22"/><line x1="4" x2="14" y1="9" y2="9"/><path d="M14 22V4a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v18"/><path d="M14 13h2a2 2 0 0 1 2 2v2a2 2 0 0 0 2 2a2 2 0 0 0 2-2V9.83a2 2 0 0 0-.59-1.42L18 5"/></svg>'
    ic_coe = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 3v18h18"/><path d="m19 9-5 5-4-4-3 3"/></svg>'
    ic_rain = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242"/><path d="M16 14v6"/><path d="M8 14v6"/><path d="M12 16v6"/></svg>'
    ic_pools = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 9a3 3 0 0 1 0 6v2a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-2a3 3 0 0 1 0-6V7a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z"/><path d="M13 5v2"/><path d="M13 17v2"/><path d="M13 11v2"/></svg>'
    ic_park = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="18" height="18" x="3" y="3" rx="3"/><path d="M9 17V7h4a3 3 0 0 1 0 6H9"/></svg>'

    return f"""<div class="home-bento-grid">
      <article class="home-bento-card is-featured">
        <div class="home-bento-head">
          <div class="home-bento-id">
            <span class="sga-icon-badge is-indigo" aria-hidden="true">{ic_cam}</span>
            <div>
              <span class="home-bento-kicker"><span class="sga-live-dot" aria-hidden="true"></span>Checkpoints · Live AI</span>
              <h2 class="home-bento-title"><a href="/travel.html">Woodlands &amp; Tuas to JB</a></h2>
            </div>
          </div>
          <a class="home-bento-arrow" href="/travel.html">Open →</a>
        </div>
        <div class="home-bento-cp-rows">
          <div class="home-bento-cp-row"><strong>Woodlands</strong><span>{cp_chip("woodlands")}</span></div>
          <div class="home-bento-cp-row"><strong>Tuas</strong><span>{cp_chip("tuas")}</span></div>
        </div>
        <div class="home-bento-links">
          <a href="/woodlands-checkpoint.html">Woodlands Cams</a>
          <a href="/tuas-checkpoint.html">Tuas Cams</a>
          <a href="/guides/jb-sg-rts-link-guide.html">RTS Link</a>
          <a href="/guides/ktm-shuttle-tebrau-woodlands-jb-train.html">KTM Train</a>
        </div>
      </article>
      <article class="home-bento-card">
        <div class="home-bento-head">
          <div class="home-bento-id">
            <span class="sga-icon-badge is-amber" aria-hidden="true">{ic_fuel}</span>
            <div>
              <span class="home-bento-kicker">Petrol · Hourly</span>
              <h2 class="home-bento-title"><a href="/singapore-petrol-prices.html">Singapore Petrol Prices</a></h2>
            </div>
          </div>
          <a class="home-bento-arrow" href="/singapore-petrol-prices.html">Compare →</a>
        </div>
        <div class="home-bento-stat"><span class="home-bento-big">{petrol_big}</span></div>
        <p class="home-bento-meta">{petrol_meta}</p>
        <div class="home-bento-links">
          <a href="/singapore-petrol-prices.html">Pump Prices</a>
          <a href="/petrol-discount-calculator.html">Card Calc</a>
        </div>
      </article>
      <article class="home-bento-card">
        <div class="home-bento-head">
          <div class="home-bento-id">
            <span class="sga-icon-badge is-violet" aria-hidden="true">{ic_coe}</span>
            <div>
              <span class="home-bento-kicker">COE · {coe_round or "Latest"}</span>
              <h2 class="home-bento-title"><a href="/latest-coe-prices.html">COE Prices &amp; PQP</a></h2>
            </div>
          </div>
          <a class="home-bento-arrow" href="/latest-coe-prices.html">Results →</a>
        </div>
        <div class="home-bento-stat"><span class="home-bento-big">{coe_big}</span></div>
        <p class="home-bento-meta">{coe_meta}</p>
        <div class="home-bento-links">
          <a href="/latest-coe-prices.html">Cat A–E</a>
          <a href="/coe-calculator.html">Loan Calc</a>
        </div>
      </article>
      <article class="home-bento-card">
        <div class="home-bento-head">
          <div class="home-bento-id">
            <span class="sga-icon-badge is-sky" aria-hidden="true">{ic_rain}</span>
            <div>
              <span class="home-bento-kicker">Weather · NEA Live</span>
              <h2 class="home-bento-title"><a href="/weather/">Rain Radar &amp; Haze PSI</a></h2>
            </div>
          </div>
          <a class="home-bento-arrow" href="/weather/">Radar →</a>
        </div>
        <div class="home-bento-stat"><span class="home-bento-big">{psi_big}</span></div>
        <p class="home-bento-meta">{psi_meta}</p>
        <div class="home-bento-links">
          <a href="/singapore/rain-forecast/">SG Rain</a>
          <a href="/malaysia/rain-forecast/">MY Rain</a>
          <a href="/singapore/haze/">Haze PSI</a>
        </div>
      </article>
      <article class="home-bento-card">
        <div class="home-bento-head">
          <div class="home-bento-id">
            <span class="sga-icon-badge is-rose" aria-hidden="true">{ic_pools}</span>
            <div>
              <span class="home-bento-kicker">SG Pools · Latest</span>
              <h2 class="home-bento-title"><a href="/4d-results.html">4D &amp; TOTO Results</a></h2>
            </div>
          </div>
          <a class="home-bento-arrow" href="/4d-results.html">Draws →</a>
        </div>
        <div class="home-bento-stat"><span class="home-bento-big">{fd_first}</span></div>
        <p class="home-bento-meta">{pools_meta}</p>
        <div class="home-bento-links">
          <a href="/4d-results.html">4D Results</a>
          <a href="/toto-results.html">TOTO Results</a>
        </div>
      </article>
      <article class="home-bento-card">
        <div class="home-bento-head">
          <div class="home-bento-id">
            <span class="sga-icon-badge is-emerald" aria-hidden="true">{ic_park}</span>
            <div>
              <span class="home-bento-kicker">Driving &amp; Housing</span>
              <h2 class="home-bento-title"><a href="/parking.html">Parking, Speed Cams &amp; BTO</a></h2>
            </div>
          </div>
          <a class="home-bento-arrow" href="/parking.html">Search →</a>
        </div>
        <div class="home-bento-stat"><span class="home-bento-big">3,498+</span><span class="home-bento-meta">carparks · {cameras_count} cams</span></div>
        <p class="home-bento-meta">{bto_note}</p>
        <div class="home-bento-links">
          <a href="/parking.html">Parking</a>
          <a href="/speed-cameras.html">Speed Cams</a>
          <a href="/housing.html">BTO Hub</a>
        </div>
      </article>
    </div>"""


def render_visit_live(weather, quick, currency, traffic):
    # Weather & PSI
    psi = ((weather or {}).get("sg_psi") or {}).get("data") or {}
    psi_range = psi.get("range") or {}
    if psi_range.get("min") is not None and psi_range.get("max") is not None:
        psi_val = f"PSI {int(psi_range['min'])}–{int(psi_range['max'])} ({html.escape(str(psi.get('band') or 'Good'))})"
    else:
        psi_val = "Live NEA Weather & PSI"

    # Next Public Holiday
    holiday_item = next((i for i in (quick or {}).get("items", []) if "Holiday" in str(i.get("label") or "")), None)
    if holiday_item:
        holiday_val = f"{html.escape(str(holiday_item.get('value') or ''))} ({html.escape(str(holiday_item.get('detail') or ''))})"
    else:
        holiday_val = "Check MOM Holiday Calendar"

    # Live Currency Snapshot
    rates = (currency or {}).get("rates") or {}
    usd = rates.get("USD")
    myr = rates.get("MYR")
    aud = rates.get("AUD")
    gbp = rates.get("GBP")
    rate_parts = []
    if usd:
        rate_parts.append(f"US${usd:.2f}")
    if myr:
        rate_parts.append(f"RM{myr:.2f}")
    if aud:
        rate_parts.append(f"A${aud:.2f}")
    if gbp:
        rate_parts.append(f"£{gbp:.2f}")
    rate_line = " · ".join(rate_parts) if rate_parts else "Live 15+ currency rates"

    # Checkpoint status for JB Day Trips
    w_status = html.escape(str(((traffic or {}).get("woodlands") or {}).get("status") or "Live"))
    tuas = (traffic or {}).get("tuas") or {}
    t_status = html.escape(outbound_count_notice(tuas, "tuas") or str(tuas.get("status") or "Live"))

    if (traffic or {}).get("schema") == 2:
        w_status = t_status = "View cameras"
    updated = html.escape(updated_label((currency or {}).get("last_updated") or (quick or {}).get("last_updated")))
    return f"""<div class="live-visit-strip">
  <div class="live-visit-chip"><span class="live-dot"></span><strong>Live SG Conditions</strong><span>{updated}</span></div>
  <div class="live-visit-cards">
    <a class="live-visit-card" href="/weather/">
      <small>Weather &amp; Air</small>
      <strong>{psi_val}</strong>
      <span>Tap for live rain radar →</span>
    </a>
    <a class="live-visit-card" href="/sgd-currency-converter.html">
      <small>1 SGD Today</small>
      <strong>{rate_line}</strong>
      <span>Open currency converter →</span>
    </a>
    <a class="live-visit-card" href="/guides/singapore-public-holidays-2027-long-weekends.html">
      <small>Next Public Holiday</small>
      <strong>{holiday_val}</strong>
      <span>Expect busier malls &amp; zoos</span>
    </a>
    <a class="live-visit-card" href="/woodlands-checkpoint.html">
      <small>JB Day Trip Traffic</small>
      <strong>Woodlands: {w_status} · Tuas: {t_status}</strong>
      <span>View live border cameras →</span>
    </a>
  </div>
</div>"""


def render_visit_events(events):
    items = (events or {}).get("items") or []
    if not items:
        return "<p class=\"section-note\">Upcoming Singapore concerts, events, and deals refresh daily.</p>"
    updated = html.escape(updated_label(events.get("last_updated")))
    grouped = {}
    for item in items:
        grouped.setdefault(item.get("category") or "Events", []).append(item)

    sections = []
    for cat, cat_items in grouped.items():
        rows = []
        for item in cat_items[:4]:
            title = html.escape(str(item.get("title") or ""))
            url = html.escape(str(item.get("url") or "#"), quote=True)
            source = html.escape(str(item.get("source") or ""))
            date_lbl = html.escape(str(item.get("date_label") or ""))
            meta = f"{source} · {date_lbl}".strip(" ·")
            rows.append(
                f'<li><a href="{url}" target="_blank" rel="noopener noreferrer nofollow">{title}</a>'
                f'<span class="event-meta">{meta}</span></li>'
            )
        sections.append(
            f'<div class="events-cat-card"><h3>{html.escape(cat)}</h3><ul class="events-list">{"".join(rows)}</ul></div>'
        )
    return f'<p class="section-note">Auto-updated hourly from official Singapore event, concert, and retail feeds · {updated}</p><div class="events-grid">{"".join(sections)}</div>'


def render_checkpoint(data, location_key, title, source_url=None, traffic=None, weather=None, history=None, crossing_eta=None):
    freshness = (
        '<p class="freshness-chip checkpoint-freshness">'
        '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></svg>'
        f'<span class="freshness-time">{html.escape(updated_label(data.get("last_updated")))}</span>'
        "</p>"
    )
    return freshness + render_checkpoint_ai(traffic, location_key, weather=weather, history=history, crossing_eta=crossing_eta) + camera_views(data, location_key, traffic)


def render_petrol(prices):
    fuel_keys = ["ron92", "ron95", "ron98", "premium", "diesel"]
    cheapest = {}
    for key in fuel_keys:
        values = [parse_number(item.get(key)) for item in prices.get("brands", [])]
        valid = [value for value in values if value is not None]
        cheapest[key] = min(valid) if valid else None

    rows = []
    for item in prices.get("brands", []):
        cells = []
        for key in fuel_keys:
            value = item.get(key, "N/A")
            current = parse_number(value)
            if current is None:
                cells.append('<span class="na">N/A</span>')
                continue
            is_cheapest = current == cheapest[key]
            cells.append(
                f'<span class="{"cheapest" if is_cheapest else ""}">'
                f'{html.escape(str(value))}'
                f'{"<small>Cheapest</small>" if is_cheapest else ""}'
                f'</span>'
            )
        rows.append(
            f"""<div class="petrol-row">
          <div class="brand-cell">
            <img src="{html.escape(str(item.get("logo", "")), quote=True)}" alt="{html.escape(str(item.get("brand", "")))} logo">
            <strong>{html.escape(str(item.get("brand", "")))}</strong>
          </div>
          {"".join(cells)}
        </div>"""
        )

    return freshness_chip(prices.get("last_updated"), prices.get("source_url") or "https://petrolprice.sg/") + f"""<div class="petrol-table" aria-label="Current Singapore petrol pump prices">
      <div class="petrol-header">
        <span>Brand</span><span>92</span><span>95</span><span>98</span><span>Premium</span><span>Diesel</span>
      </div>
      {"".join(rows)}
    </div>
    <div class="note">Source: {html.escape(prices.get("source_name", ""))}. Last updated: {timestamp(prices.get("last_updated"))}. Listed pump prices in SGD per litre.</div>"""


def render_coe(data):
    category_names = {
        "Category A": "Cat A - Cars up to 1600cc / 130bhp",
        "Category B": "Cat B - Cars above 1600cc / 130bhp",
        "Category C": "Cat C - Goods Vehicle & Bus",
        "Category D": "Cat D - Motorcycle",
        "Category E": "Cat E - Open Category",
    }
    rows = [
        freshness_chip(data.get("last_updated"), data.get("source_url") or "https://data.gov.sg/"),
        f"""<div class="row">
      <span>Latest bidding</span>
      <strong>{html.escape(str(data.get("latest_month", "")))} - {html.escape(str(data.get("latest_bidding_label", "")))}</strong>
    </div>"""
    ]
    for item in data.get("latest", []):
        change = item.get("change", 0) or 0
        arrow = "▲" if change > 0 else "▼" if change < 0 else "—"
        trend = "up" if change > 0 else "down" if change < 0 else ""
        percent = abs(item.get("change_percent", 0) or 0)
        rows.append(
            f"""<div class="row">
      <span>{html.escape(category_names.get(item.get("category"), str(item.get("category", ""))))}</span>
      <strong>{money(item.get("premium", 0))}<br>
        <small class="{trend}">{arrow} {money(abs(change))} ({percent:g}%)</small>
      </strong>
    </div>"""
        )
    rows.append(
        f'<div class="note">Source: {html.escape(data.get("source_name", ""))}. Last updated: {timestamp(data.get("last_updated"))}.</div>'
    )
    return "\n".join(rows)


def render_bto(data):
    grouped = {}
    for item in data.get("projects", []):
        town = item.get("town", "Unknown")
        entry = grouped.setdefault(
            town,
            {"stage": item.get("stage", "Upcoming"), "types": set(), "projects": 0},
        )
        entry["projects"] += 1
        entry["types"].update(
            part.strip()
            for part in str(item.get("flat_types", "")).split(",")
            if part.strip()
        )

    tiles = []
    for town, item in grouped.items():
        types = ", ".join(sorted(item["types"]))
        count = item["projects"]
        tiles.append(
            f"""<div class="bto-tile">
        <div>
          <span class="bto-town">{html.escape(town)}</span>
          <p>{html.escape(types)}</p>
          <small>{count} project{"s" if count != 1 else ""} available</small>
        </div>
        <div class="bto-status"><strong>{html.escape(str(item["stage"]))}</strong></div>
      </div>"""
        )

    return f"""<div class="row">
      <span>Latest HDB portal data</span>
      <strong>{len(data.get("projects", []))} upcoming project entries</strong>
    </div>
    <div class="bto-grid">{"".join(tiles)}</div>
    <div class="note">Source: {html.escape(data.get("source_name", ""))}. Last updated: {timestamp(data.get("last_updated"))}. {html.escape(data.get("note", ""))}</div>"""


def draw_day(value):
    try:
        return datetime.strptime(str(value), "%a, %d %b %Y").date()
    except (ValueError, TypeError):
        return None


def set_date_modified(filename, value):
    path = ROOT / filename
    text = path.read_text(encoding="utf-8")
    pattern = re.compile(r'("dateModified":\s*")[0-9]{4}-[0-9]{2}-[0-9]{2}(")')
    updated, count = pattern.subn(rf"\g<1>{value}\g<2>", text, count=1)
    if count:
        path.write_text(updated, encoding="utf-8")


def render_sgpools(data, kind):
    entry = data.get(kind) or {}
    draw_date = entry.get("draw_date")
    draw_no = entry.get("draw_no")
    day = draw_day(draw_date)
    source = html.escape(str(data.get("source_name") or "Singapore Pools"))

    updated = ""
    if day:
        updated = (
            '<p class="note pool-updated">Last updated: '
            f'<time datetime="{day.isoformat()}">{day.day} {day.strftime("%b %Y")}</time></p>'
        )

    if not draw_date or not draw_no:
        return updated + '\n<p class="note">Results are unavailable right now. Check the official Singapore Pools result.</p>'

    heading = "Latest 4D Result" if kind == "four_d" else "Latest TOTO Result"
    title = f"<h3>{heading}</h3><span>{html.escape(str(draw_date))} · Draw {html.escape(str(draw_no))}</span>"

    if kind == "four_d":
        starter = [html.escape(str(value)) for value in entry.get("starter") or []]
        consolation = [html.escape(str(value)) for value in entry.get("consolation") or []]
        prizes = []
        for css, label, value in (
            (" first", "1st Prize", entry.get("first_prize")),
            ("", "2nd Prize", entry.get("second_prize")),
            ("", "3rd Prize", entry.get("third_prize")),
        ):
            if value is None:
                continue
            prizes.append(
                f'<div class="sgpools-prize{css}"><span>{label}</span>'
                f"<strong>{html.escape(str(value))}</strong></div>"
            )
        panel = f"""<div class="pool-panel pool-panel-main">
  <div class="pool-panel-title">{title}</div>
  <div class="pool-summary-strip">
    <span>Top prize: <strong>{html.escape(str(entry.get("first_prize", "")))}</strong></span>
    <span>Starter: <strong>{len(starter)}</strong></span>
    <span>Consolation: <strong>{len(consolation)}</strong></span>
  </div>
  <div class="sgpools-prizes">{"".join(prizes)}</div>
  <div class="pool-number-section">
    <div><h4>Starter Prizes</h4><div class="number-grid">{"".join(f"<span>{number}</span>" for number in starter)}</div></div>
    <div><h4>Consolation Prizes</h4><div class="number-grid">{"".join(f"<span>{number}</span>" for number in consolation)}</div></div>
  </div>
</div>"""
    else:
        numbers = [html.escape(str(value)) for value in entry.get("winning_numbers") or []]
        next_jack = html.escape(str(entry.get("next_jackpot") or ""))
        next_date = html.escape(str(entry.get("next_draw_date") or ""))
        snowball = '<span class="lot-pill is-limited" style="margin-left:6px;">Snowball</span>' if entry.get("is_snowball") else ""
        g1_prize = str(entry.get("group1_prize") or "").strip()
        g1_win = str(entry.get("group1_winners") or "").strip()
        g1_html = (
            f'<span>Last Group 1: <strong>{html.escape(g1_prize)}</strong> ({html.escape(g1_win)} share{"s" if g1_win != "1" else ""})</span>'
            if g1_prize and g1_win and g1_win != "-"
            else (f'<span>Last Group 1: <strong>{html.escape(g1_prize)}</strong> (Unclaimed — Snowballs!)</span>' if g1_prize else "")
        )
        next_strip = (
            f"""<div class="pool-summary-strip" style="margin-top:12px;">
    <span>Next Jackpot: <strong>{next_jack}</strong>{snowball}</span>
    {f'<span>Next Draw: <strong>{next_date}</strong></span>' if next_date else ''}
    {g1_html}
  </div>"""
            if next_jack
            else ""
        )
        panel = f"""<div class="pool-panel">
  <div class="pool-panel-title">{title}</div>
  <div class="toto-numbers">{"".join(f"<span>{number}</span>" for number in numbers)}</div>
  <div class="toto-additional compact"><span>Additional Number</span><strong>{html.escape(str(entry.get("additional_number", "")))}</strong></div>
  {next_strip}
</div>"""

    return f"""{updated}
{panel}
<div class="note">Source: {source}.</div>"""


def sitemap_entry(url, lastmod=None):
    lastmod_line = f"\n    <lastmod>{lastmod}</lastmod>" if lastmod else ""
    return f"""  <url>
    <loc>{url}</loc>{lastmod_line}
  </url>"""


def page_is_noindex(text):
    for tag in re.findall(r"<meta\b[^>]*>", text, flags=re.I):
        if re.search(r"\bname\s*=\s*['\"]robots['\"]", tag, flags=re.I) and re.search(r"noindex", tag, flags=re.I):
            return True
    return False


def guide_page_url(path):
    if path.name == "index.html":
        return "https://sgalerts.com/guides/"
    return f"https://sgalerts.com/guides/{path.name}"


def existing_sitemap_lastmods(path=None):
    sitemap = path or (ROOT / "sitemap.xml")
    if not sitemap.exists():
        return {}
    found = {}
    for block in re.findall(r"<url>(.*?)</url>", sitemap.read_text(encoding="utf-8"), flags=re.S):
        loc = re.search(r"<loc>\s*(.*?)\s*</loc>", block)
        lastmod = re.search(r"<lastmod>\s*(.*?)\s*</lastmod>", block)
        if loc:
            found[loc.group(1)] = lastmod.group(1) if lastmod else None
    return found


def guide_sitemap_urls(preserved=None):
    """Every indexable guides/*.html page. lastmod stays with the page."""
    preserved = existing_sitemap_lastmods() if preserved is None else preserved
    pages = []
    index = ROOT / "guides" / "index.html"
    if index.exists():
        pages.append(index)
    pages.extend(path for path in sorted((ROOT / "guides").glob("*.html")) if path.name != "index.html")
    urls = []
    for path in pages:
        text = path.read_text(encoding="utf-8")
        if page_is_noindex(text):
            continue
        url = guide_page_url(path)
        lastmod = preserved.get(url)
        if not lastmod:
            match = re.search(r'"dateModified"\s*:\s*["\'](\d{4}-\d{2}-\d{2})', text)
            lastmod = match.group(1) if match else None
        urls.append((url, lastmod))
    return urls


def render_sitemap(dates, preserved=None):
    urls = [
        ("https://sgalerts.com/", dates.get("home")),
        ("https://sgalerts.com/visit-singapore.html", dates.get("visit") or dates.get("home")),
        ("https://sgalerts.com/sgd-currency-converter.html", dates.get("currency") or dates.get("home")),
        ("https://sgalerts.com/singapore-gst-refund-calculator.html", dates.get("home")),
        ("https://sgalerts.com/news.html", dates.get("home")),
        ("https://sgalerts.com/travel.html", dates.get("checkpoints")),
        ("https://sgalerts.com/woodlands-checkpoint.html", dates.get("checkpoints")),
        ("https://sgalerts.com/tuas-checkpoint.html", dates.get("checkpoints")),
        ("https://sgalerts.com/housing.html", dates.get("bto")),
        ("https://sgalerts.com/bto-launches.html", dates.get("bto")),
        ("https://sgalerts.com/bto-mortgage-calculator.html", dates.get("bto")),
        ("https://sgalerts.com/singapore-petrol-prices.html", dates.get("petrol")),
        ("https://sgalerts.com/petrol-discount-calculator.html", dates.get("petrol")),
        ("https://sgalerts.com/latest-coe-prices.html", dates.get("coe")),
        ("https://sgalerts.com/coe-calculator.html", dates.get("coe")),
        ("https://sgalerts.com/parking.html", dates.get("home")),
        ("https://sgalerts.com/speed-cameras.html", dates.get("home")),
        ("https://sgalerts.com/singapore-fixed-deposit-rates.html", dates.get("savings") or dates.get("home")),
        ("https://sgalerts.com/4d-results.html", dates.get("pools")),
        ("https://sgalerts.com/toto-results.html", dates.get("pools")),
        ("https://sgalerts.com/weather/", dates.get("weather")),
        ("https://sgalerts.com/singapore/rain-forecast/", dates.get("weather")),
        ("https://sgalerts.com/malaysia/rain-forecast/", dates.get("weather")),
        ("https://sgalerts.com/singapore/haze/", dates.get("weather")),
        ("https://sgalerts.com/malaysia/haze/", dates.get("weather")),
        *guide_sitemap_urls(preserved),
        ("https://sgalerts.com/about.html", "2026-09-17"),
        ("https://sgalerts.com/contact.html", "2026-09-17"),
        ("https://sgalerts.com/privacy-policy.html", "2026-11-06"),
        ("https://sgalerts.com/terms.html", "2026-09-17"),
    ]
    body = "\n\n".join(sitemap_entry(url, lastmod) for url, lastmod in urls)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{body}
</urlset>
"""


def main():
    checkpoints = load_json("checkpoints.json")
    petrol = load_json("petrol-prices.json")
    coe = load_json("coe-prices.json")
    bto = load_json("bto-projects.json")

    try:
        traffic = matched_traffic(load_json("checkpoint-traffic.json"), checkpoints, datetime.now(timezone.utc))
    except FileNotFoundError:
        traffic = None

    weather_path = DATA / "weather.json"
    weather = json.loads(weather_path.read_text(encoding="utf-8")) if weather_path.exists() else {}
    history_path = DATA / "checkpoint-history.json"
    history = json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else {}
    eta_path = DATA / "crossing-eta.json"
    crossing_eta = json.loads(eta_path.read_text(encoding="utf-8")) if eta_path.exists() else {}

    replace_static_block(
        "woodlands-checkpoint.html",
        "WOODLANDS",
        render_checkpoint(
            checkpoints,
            "woodlands",
            "Woodlands Checkpoint",
            "https://onemotoring.lta.gov.sg/content/onemotoring/home/driving/traffic_information/traffic-cameras/woodlands.html",
            traffic=traffic,
            weather=weather,
            history=history,
            crossing_eta=crossing_eta,
        ),
    )
    replace_static_block(
        "tuas-checkpoint.html",
        "TUAS",
        render_checkpoint(
            checkpoints,
            "tuas",
            "Tuas Checkpoint",
            "https://onemotoring.lta.gov.sg/content/onemotoring/home/driving/traffic_information/traffic-cameras/tuas.html",
            traffic=traffic,
            weather=weather,
            history=history,
            crossing_eta=crossing_eta,
        ),
    )
    for filename, location_key in (("woodlands-checkpoint.html", "woodlands"), ("tuas-checkpoint.html", "tuas")):
        cameras = checkpoints.get(location_key) or []
        set_camera_preload(filename, cameras[0].get("image") if cameras else "")
    if traffic and "<!-- STATIC:TRAVEL-ADVISOR:START -->" in (ROOT / "travel.html").read_text(encoding="utf-8"):
        replace_static_block("travel.html", "TRAVEL-ADVISOR", render_travel_advisor(traffic, weather=weather))
    replace_static_block(
        "travel.html",
        "TRAVEL-WOODLANDS-CAMS",
        render_checkpoint_ai(traffic, "woodlands", weather=weather, history=history, crossing_eta=crossing_eta)
        + camera_views(checkpoints, "woodlands", traffic, preview=True),
    )
    replace_static_block(
        "travel.html",
        "TRAVEL-TUAS-CAMS",
        render_checkpoint_ai(traffic, "tuas", weather=weather, history=history, crossing_eta=crossing_eta)
        + camera_views(checkpoints, "tuas", traffic, preview=True),
    )
    replace_static_block("singapore-petrol-prices.html", "PETROL", render_petrol(petrol))
    replace_static_block("latest-coe-prices.html", "COE", render_coe(coe))
    replace_static_block("bto-launches.html", "BTO", render_bto(bto))
    replace_static_block("housing.html", "BTO", render_bto(bto))

    optional = {}
    for key, filename in {
        "news": "news.json",
        "quick": "quick-info.json",
        "pools": "sgpools-results.json",
        "petrol_discounts": "petrol-discounts.json",
        "speed_cameras": "speed-cameras.json",
        "currency": "currency-rates.json",
        "events": "sg-events.json",
        "carparks": "carparks.json",
        "savings": "savings-rates.json",
    }.items():
        try:
            optional[key] = load_json(filename)
        except FileNotFoundError:
            optional[key] = {}

    if optional.get("petrol_discounts"):
        replace_static_block(
            "singapore-petrol-prices.html",
            "PETROL-DISCOUNTS",
            render_petrol_discounts_static(petrol, optional["petrol_discounts"]),
        )
    if optional.get("speed_cameras"):
        replace_static_block(
            "speed-cameras.html",
            "SPEED-CAMERAS",
            render_speed_cameras_directory(optional["speed_cameras"]),
        )
    if optional.get("carparks") and (ROOT / "parking.html").exists():
        replace_static_block(
            "parking.html",
            "PARKING-MALLS",
            render_parking_malls_static(optional["carparks"]),
        )
    if optional.get("savings") and (ROOT / "singapore-fixed-deposit-rates.html").exists():
        replace_static_block(
            "singapore-fixed-deposit-rates.html",
            "SAVINGS-MAS",
            render_savings_mas(optional["savings"]),
        )
        replace_static_block(
            "singapore-fixed-deposit-rates.html",
            "SAVINGS-FD",
            render_savings_fd(optional["savings"]),
        )

    if optional.get("news"):
        replace_static_block("news.html", "NEWS", render_news_static(optional["news"]))
        replace_static_block("index.html", "NEWS", render_news_teaser(optional["news"], limit=6))

    pools = optional["pools"]
    if pools:
        for filename, kind, marker in (
            ("4d-results.html", "four_d", "FOURD"),
            ("toto-results.html", "toto", "TOTO"),
        ):
            replace_static_block(filename, marker, render_sgpools(pools, kind))
            day = draw_day((pools.get(kind) or {}).get("draw_date"))
            if day:
                set_date_modified(filename, day.isoformat())

    dynamic_dates = {
        "checkpoints": date_only(checkpoints.get("last_updated")),
        "petrol": date_only(petrol.get("last_updated")),
        "coe": date_only(coe.get("last_updated")),
        "bto": date_only(bto.get("last_updated")),
        "news": date_only(optional["news"].get("last_updated")),
        "pools": date_only(optional["pools"].get("last_updated")),
    }
    replace_static_block("travel.html", "TRAVEL-BRIEFING", render_travel_briefing(checkpoints, traffic, weather))
    cameras_count = int((optional.get("speed_cameras") or {}).get("count") or len((optional.get("speed_cameras") or {}).get("cameras") or []) or 100)
    replace_static_block(
        "index.html",
        "HOME-SNAPSHOT",
        render_home_snapshot(
            traffic,
            petrol,
            coe,
            bto,
            weather,
            pools,
            cameras_count=cameras_count,
            crossing_eta=crossing_eta,
        ),
    )
    if (ROOT / "visit-singapore.html").exists():
        replace_static_block(
            "visit-singapore.html",
            "VISIT-LIVE",
            render_visit_live(weather, optional.get("quick"), optional.get("currency"), traffic),
        )
        replace_static_block(
            "visit-singapore.html",
            "VISIT-EVENTS",
            render_visit_events(optional.get("events")),
        )
    dynamic_dates["currency"] = date_only((optional.get("currency") or {}).get("last_updated"))
    dynamic_dates["savings"] = date_only((optional.get("savings") or {}).get("last_updated"))
    dynamic_dates["visit"] = max(
        (d for d in (dynamic_dates["currency"], date_only((optional.get("events") or {}).get("last_updated")), dynamic_dates.get("checkpoints")) if d),
        default=None,
    )
    for fname, dkey in (
        ("singapore-petrol-prices.html", "petrol"),
        ("latest-coe-prices.html", "coe"),
        ("bto-launches.html", "bto"),
        ("woodlands-checkpoint.html", "checkpoints"),
        ("tuas-checkpoint.html", "checkpoints"),
    ):
        if dynamic_dates.get(dkey):
            set_date_modified(fname, dynamic_dates[dkey])
    dynamic_dates["weather"] = max((date_only(feed.get("attempted_at")) for feed in weather.values() if feed.get("attempted_at")), default=None)
    home_dates = [
        *dynamic_dates.values(),
        date_only(optional["news"].get("last_updated")),
        date_only(optional["quick"].get("last_updated")),
    ]
    dynamic_dates["home"] = max((date for date in home_dates if date), default=None)
    # Read lastmods before overwriting so guide dates are not reset on each data run.
    (ROOT / "sitemap.xml").write_text(render_sitemap(dynamic_dates, existing_sitemap_lastmods()), encoding="utf-8")
    print("Rendered specialist HTML pages and sitemap.")


if __name__ == "__main__":
    main()
