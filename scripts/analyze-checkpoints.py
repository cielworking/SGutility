"""
Analyze live LTA Woodlands & Tuas checkpoint camera images with Apache-2.0 YOLOX-M (ONNX)
using per-camera road-focused SAHI zoom tiles and lane direction polygons, writing
data/checkpoint-traffic.json and data/checkpoint-history.json.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

BASE_DIR = Path(__file__).resolve().parents[1]
CHECKPOINTS_FILE = BASE_DIR / "data" / "checkpoints.json"
TRAFFIC_FILE = BASE_DIR / "data" / "checkpoint-traffic.json"
HISTORY_FILE = BASE_DIR / "data" / "checkpoint-history.json"
CUSTOM_MODEL_PATH = BASE_DIR / ".cache" / "models" / "sgalerts_custom.onnx"
MODEL_PATH = BASE_DIR / ".cache" / "models" / "yolox_m.onnx"
MODEL_URL = "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_m.onnx"

SGT = timezone(timedelta(hours=8), name="SGT")
VEHICLE_CLASSES = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
MAX_HISTORY_ENTRIES = 2880  # ~30 days (4 weeks) at 15-minute cadence
DASHBOARD_CAMERA_IDS = {
    "woodlands": ["2701", "2702"],
    "tuas": ["4703", "4713"],
}

# Direction polygons in 1920x1069 camera pixel space for the 2 dashboard cameras per checkpoint.
# Detections outside all road polygons (trees, sea reflections, distant buildings) are ignored.
CAMERA_ZONES = {
    "2701": {
        "name": "Woodlands Causeway",
        "zones": {
            # Upper-left carriageway above the Causeway central concrete median: outbound traffic heading UP-RIGHT to Johor Bahru
            "towards_jb": [(230, 955), (1920, 155), (1920, 245), (470, 1069)],
            # Lower-right carriageway & motorcycle lane between central median and KTM railway fence: inbound DOWN-LEFT to Woodlands (SG)
            "towards_sg": [(470, 1069), (1920, 245), (1920, 385), (735, 1069)],
        },
    },
    "2702": {
        "name": "Woodlands Checkpoint / BKE",
        "zones": {
            # Upper outbound BKE queue + dedicated CAUSEWAY approach ramp + right-hand elevated motorcycle flyover
            "towards_jb": [(440, 0), (560, 0), (660, 260), (1920, 400), (1920, 1069), (1230, 1069), (1060, 780), (820, 550), (520, 330), (440, 180)],
            # Left BKE carriageway exiting Woodlands Checkpoint into Singapore (stops above BKE City gantry sign at y=860)
            "towards_sg": [(300, 0), (425, 0), (470, 350), (520, 860), (310, 860)],
        },
    },
    "4703": {
        "name": "Tuas Second Link",
        "zones": {
            # Above/right of central divider: traffic heading into Singapore
            "towards_sg": [(185, 0), (1200, 0), (1920, 320), (1920, 650), (1320, 420), (700, 175)],
            # Lower/left viaduct & curved ramp (hugging deck, excluding sea/piers): bikes & vehicles towards JB
            "towards_jb": [(0, 0), (185, 0), (700, 175), (1320, 420), (1760, 580), (1720, 880), (1160, 950), (750, 920), (200, 1040), (0, 1040), (0, 680), (650, 480), (680, 350), (0, 130)],
        },
        # Weekday morning & coned contraflow: orange cones split the viaduct so outer/middle lanes carry JB->SG traffic
        "contraflow_zones": {
            "towards_sg": [(185, 0), (1920, 0), (1920, 860), (1760, 840), (1560, 745), (1320, 565), (1020, 415), (720, 285), (460, 185), (185, 65)],
            "towards_jb": [(0, 0), (185, 0), (185, 65), (460, 185), (720, 285), (1020, 415), (1320, 565), (1560, 745), (1760, 840), (1720, 880), (1160, 950), (750, 920), (200, 1040), (0, 1040), (0, 680), (650, 480), (680, 350), (0, 130)],
        },
    },
    "4713": {
        "name": "Tuas Checkpoint (Outbound to Johor)",
        "zones": {
            # Right-hand viaduct heading towards Johor + bottom horizontal motorcycle approach lane (excludes median barrier blocks)
            "towards_jb": [(1180, 20), (1860, 20), (1920, 480), (1920, 910), (0, 910), (0, 770), (1640, 770), (1640, 650), (1380, 620), (1200, 560)],
        },
    },
    "4712": {
        "name": "AYE / Tuas Checkpoint",
        "zones": {
            "towards_jb": [(250, 0), (720, 0), (1100, 1069), (240, 1069)],
            "towards_sg": [(720, 0), (1920, 0), (1920, 1069), (1100, 1069)],
        },
    },
}


def point_in_polygon(x: float, y: float, polygon: list[tuple[int, int]]) -> bool:
    inside = False
    n = len(polygon)
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-9) + xi):
            inside = not inside
        j = i
    return inside


def is_tuas_contraflow(iso_ts: str | None) -> bool:
    try:
        dt = datetime.fromisoformat(iso_ts) if iso_ts else datetime.now(SGT)
        dt_sgt = dt.astimezone(SGT)
    except Exception:
        dt_sgt = datetime.now(SGT)
    wd = dt_sgt.weekday()  # 0=Mon .. 6=Sun
    hour = dt_sgt.hour + dt_sgt.minute / 60.0
    # Weekday morning peak (Mon-Fri 05:00-10:00 SGT) + Sunday evening/night return peak (Sun 15:00-24:00, Mon 00:00-01:00 SGT)
    return (
        (wd < 5 and 5.0 <= hour < 10.0)
        or (wd == 6 and hour >= 15.0)
        or (wd == 0 and hour < 1.0)
    )


# Middle viaduct wedge on Camera 4703 (Tuas Second Link) that switches direction when ICA deploys
# contraflow cones: white headlights face the camera when contraflow is active (towards SG), while
# red tail-lights face the camera during normal outbound flow (towards JB).
# Inset inside the core middle viaduct lane on Camera 4703 (away from the upper concrete divider
# where normal towards_sg bus headlights shine, and away from the floodlit bottom-right ramp).
TUAS_4703_CONTRAFLOW_WEDGE = [
    (260, 55),
    (680, 205),
    (1280, 445),
    (1580, 580),
    (1520, 685),
    (1240, 535),
    (960, 405),
    (660, 275),
    (260, 115),
]

# Daytime diagonal cone & red/white water-barrier corridor on Camera 4703 (1920x1069 space),
# split into 4 sequential segments from upper-mid viaduct (x=740) down to the barrier mouth (x=1685).
# Requires warm orange/red cone pixels across multiple segments + strong barrier-flare presence so a
# single red car cannot false-trigger contraflow, while comparing against adjacent grey ramp asphalt.
TUAS_4703_CONE_SEGMENTS = [
    [(740, 250), (1020, 355), (1000, 420), (720, 310)],   # Segment 1: upper-mid orange cones
    [(1020, 355), (1300, 465), (1280, 535), (1000, 420)], # Segment 2: mid viaduct orange cones
    [(1300, 465), (1520, 560), (1495, 635), (1280, 535)], # Segment 3: lower-mid orange cones
    [(1520, 560), (1685, 630), (1650, 710), (1495, 635)], # Segment 4: bottom-right red/white water barriers & cones
]
TUAS_4703_CONE_REF_ASPHALT = [(760, 450), (1150, 560), (1100, 680), (720, 560)]


def detect_4703_daytime_cones(arr, W: int, H: int) -> bool | None:
    """
    Inspect the 4 diagonal cone/barrier segments on Camera 4703 during daytime.
    Returns True if orange cones + red/white barriers are visually deployed across the corridor,
    or None if inconclusive (falls back to schedule).
    """
    import numpy as np
    from PIL import Image, ImageDraw

    sx, sy = W / 1920.0, H / 1069.0
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    # Orange traffic cones & red water-filled barriers on grey asphalt
    warm = ((r - g) >= 16.0) & ((r - b) >= 22.0) & (r >= 100.0) & (g >= b - 12.0)

    def mask_ratio(poly_1920):
        scaled = [(int(round(x * sx)), int(round(y * sy))) for x, y in poly_1920]
        m = Image.new("L", (W, H), 0)
        ImageDraw.Draw(m).polygon(scaled, fill=255)
        roi = np.asarray(m) > 0
        return float(np.mean(warm[roi])) if np.any(roi) else 0.0

    seg_ratios = [mask_ratio(seg) for seg in TUAS_4703_CONE_SEGMENTS]
    ref_ratio = mask_ratio(TUAS_4703_CONE_REF_ASPHALT)

    # Count how many of the 3 upstream cone segments have orange cones above the grey-asphalt baseline
    active_cone_segs = sum(1 for ratio in seg_ratios[:3] if ratio >= max(0.0018, ref_ratio * 2.5))
    barrier_mouth_ratio = seg_ratios[3]

    # Cones + red/white barrier flare present along the diagonal line -> contraflow is physically active
    if barrier_mouth_ratio >= 0.035 and active_cone_segs >= 2:
        return True
    return None


def detect_4703_contraflow(img, iso_ts: str | None = None) -> bool:
    import numpy as np
    from PIL import Image, ImageDraw

    scheduled = is_tuas_contraflow(iso_ts)
    W, H = img.size
    if W < 320 or H < 200:
        return scheduled

    sx, sy = W / 1920.0, H / 1069.0
    poly = [(int(round(x * sx)), int(round(y * sy))) for x, y in TUAS_4703_CONTRAFLOW_WEDGE]
    mask_img = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask_img).polygon(poly, fill=255)
    roi = np.asarray(mask_img) > 0
    if not np.any(roi):
        return scheduled

    arr = np.asarray(img, dtype=np.float32)
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    sky_luma = float(np.mean(luma[: max(1, int(H * 0.15)), int(W * 0.55) :]))
    if sky_luma >= 105.0:
        cone_detected = detect_4703_daytime_cones(arr, W, H)
        if cone_detected is not None:
            return cone_detected
        return scheduled

    # Saturated white headlights only (excludes white car roofs/concrete under floodlights)
    white_hl = (r >= 242.0) & (g >= 242.0) & (b >= 235.0) & (np.abs(r - b) < 25.0)
    red_tl = (r >= 150.0) & ((r - np.maximum(g, b)) >= 40.0)
    white_ratio = float(np.mean(white_hl[roi]))
    red_ratio = float(np.mean(red_tl[roi]))

    # Strong visual red-taillight stream in middle wedge => normal JB-bound flow
    if red_ratio >= 0.012 and red_ratio >= 2.0 * max(white_ratio, 0.001):
        return False
    # Strong blazing white-headlight stream with negligible taillights => contraflow active (e.g. PH / Sat night)
    if white_ratio >= 0.025 and red_ratio < 0.008 and white_ratio >= 4.0 * max(red_ratio, 0.002):
        return True
    return scheduled


def classify_direction(
    camera_id: str,
    cx: float,
    cy: float,
    width: int,
    height: int,
    iso_ts: str | None = None,
    contraflow_active: bool | None = None,
) -> str:
    # Normalize coordinates to 1920x1069 reference frame
    nx = cx * (1920.0 / max(1, width))
    ny = cy * (1069.0 / max(1, height))
    cam_cfg = CAMERA_ZONES.get(str(camera_id))
    if not cam_cfg:
        return "other"
    use_contraflow = (
        ("contraflow_zones" in cam_cfg)
        and (contraflow_active if contraflow_active is not None else is_tuas_contraflow(iso_ts))
    )
    zones = cam_cfg["contraflow_zones"] if use_contraflow else cam_cfg["zones"]
    for direction, poly in zones.items():
        if point_in_polygon(nx, ny, poly):
            return direction
    return "ignored"


def load_level(weighted_score: float, smooth_max: float = 25.0, moderate_max: float = 45.0) -> str:
    if weighted_score <= smooth_max:
        return "Smooth"
    if weighted_score <= moderate_max:
        return "Moderate"
    return "Heavy"


# Per-camera road-focused SAHI zoom tiles in 1920x1069 reference coordinates.
# Concentrates inference resolution on distant Causeway/viaduct decks & motorcycle lanes
# instead of wasting compute on sky, sea, and buildings.
CAMERA_TILES = {
    "2701": [
        (1220, 200, 1920, 520),   # Far Causeway deck (small distant cars & buses)
        (920, 360, 1620, 740),    # Mid-far Causeway deck & inbound motorcycle lane
        (560, 520, 1320, 960),    # Mid Causeway deck & water-pipe motorcycle lane
        (260, 680, 1080, 1069),   # Near Causeway deck (both directions)
    ],
    "2702": [
        (300, 0, 1060, 520),      # Distant BKE / Woodlands Checkpoint lanes
        (300, 260, 1260, 860),    # Mid BKE both directions
        (860, 340, 1920, 1069),   # Right outbound queues towards Woodlands
        (1150, 420, 1880, 1040),  # Tight zoom on elevated motorcycle flyover
        (280, 520, 1260, 1069),   # Lower inbound & outbound lanes
    ],
    "4703": [
        (100, 0, 1020, 420),      # Far Tuas Second Link viaduct
        (560, 120, 1520, 680),    # Mid viaduct both directions & contraflow zone
        (1160, 220, 1920, 840),   # Right viaduct towards SG / contraflow
        (0, 360, 960, 1040),      # Lower-left curved motorcycle & car ramp
        (740, 480, 1780, 1040),   # Lower-mid viaduct ramp towards JB
    ],
    "4713": [
        (1160, 10, 1880, 520),    # Far JOHOR viaduct top
        (1180, 320, 1920, 920),   # Mid JOHOR viaduct merge
        (0, 620, 800, 960),       # Bottom horizontal motorcycle approach (left)
        (600, 620, 1440, 960),    # Bottom horizontal motorcycle approach (mid-right)
    ],
    "4712": [
        (240, 0, 1120, 580),      # Distant AYE towards Tuas
        (240, 460, 1180, 1069),   # Near AYE towards Tuas
        (720, 0, 1920, 600),      # Distant AYE towards SG
        (900, 460, 1920, 1069),   # Near AYE towards SG
    ],
}


def ensure_model() -> Path:
    custom_env = os.environ.get("SGALERTS_CUSTOM_ONNX", "").strip()
    if custom_env:
        env_path = Path(custom_env)
        if env_path.exists() and env_path.stat().st_size > 1_000_000:
            return env_path
    if CUSTOM_MODEL_PATH.exists() and CUSTOM_MODEL_PATH.stat().st_size > 1_000_000:
        return CUSTOM_MODEL_PATH
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not MODEL_PATH.exists() or MODEL_PATH.stat().st_size < 50_000_000:
        print(f"Downloading YOLOX-M ONNX model to {MODEL_PATH}...")
        urllib.request.urlretrieve(MODEL_URL, MODEL_PATH)
    return MODEL_PATH


def build_camera_tiles(camera_id: str | None, width: int, height: int) -> list[tuple[int, int, int, int]]:
    regions: list[tuple[int, int, int, int]] = [(0, 0, width, height)]
    if width < 640 or height < 640:
        return regions
    preset = CAMERA_TILES.get(str(camera_id or ""))
    if preset:
        sx, sy = width / 1920.0, height / 1069.0
        for x1, y1, x2, y2 in preset:
            rx1 = max(0, min(width - 1, int(round(x1 * sx))))
            ry1 = max(0, min(height - 1, int(round(y1 * sy))))
            rx2 = max(rx1 + 1, min(width, int(round(x2 * sx))))
            ry2 = max(ry1 + 1, min(height, int(round(y2 * sy))))
            regions.append((rx1, ry1, rx2, ry2))
        return regions
    xs = [0, max(0, (width - 640) // 2), max(0, width - 640)]
    ys = [0, max(0, height - 640)]
    for y in ys:
        for x in xs:
            regions.append((x, y, min(width, x + 640), min(height, y + 640)))
    return regions


YOLO11_4CLASS_TO_COCO = {0: 2, 1: 3, 2: 5, 3: 7}


def detect_onnx_format(sess) -> str:
    """Detect ONNX output layout: 'yolo26_e2e' (1, N, 6), 'yolo11' (1, 4+C, N), or 'yolox' (1, N, 5+C)."""
    shape = sess.get_outputs()[0].shape
    if len(shape) == 3:
        d1, d2 = shape[1], shape[2]
        if isinstance(d2, int) and d2 == 6:
            return "yolo26_e2e"
        if isinstance(d1, int) and isinstance(d2, int) and d1 < d2:
            return "yolo11"
    return "yolox"


def is_yolo11_session(sess) -> bool:
    return detect_onnx_format(sess) == "yolo11"


def decode_yolo26_e2e_outputs(outputs, num_custom_classes: int = 4):
    import numpy as np

    # Ultralytics YOLO26 NMS-free end-to-end ONNX output: (1, max_det, 6) -> [x1, y1, x2, y2, conf, cls_id]
    preds = outputs[0][0]
    if preds.size == 0:
        return np.empty((0, 4)), np.empty((0,), dtype=int), np.empty((0,))
    xyxy = preds[:, :4].astype(np.float32)
    conf = preds[:, 4].astype(np.float32)
    raw_ids = preds[:, 5].astype(int)
    # If all detected class IDs are within 0..3 and model is a 4-class custom distilled student, remap to COCO IDs
    if len(raw_ids) and int(raw_ids.max()) < num_custom_classes:
        cls_ids = np.vectorize(lambda c: YOLO11_4CLASS_TO_COCO.get(int(c), -1))(raw_ids)
    else:
        cls_ids = raw_ids
    return xyxy, cls_ids, conf


def split_smart_zoom_subtiles(rx1: int, ry1: int, rx2: int, ry2: int, overlap: float = 0.12) -> list[tuple[int, int, int, int]]:
    """Split a dense/jammed road tile into 2x2 overlapping super-zoom subtiles (~2x closer resolution)."""
    rw, rh = rx2 - rx1, ry2 - ry1
    if rw < 420 or rh < 260:
        return []
    mx = rx1 + rw // 2
    my = ry1 + rh // 2
    ox = int(rw * overlap)
    oy = int(rh * overlap)
    return [
        (rx1, ry1, min(rx2, mx + ox), min(ry2, my + oy)),
        (max(rx1, mx - ox), ry1, rx2, min(ry2, my + oy)),
        (rx1, max(ry1, my - oy), min(rx2, mx + ox), ry2),
        (max(rx1, mx - ox), max(ry1, my - oy), rx2, ry2),
    ]


def preprocess_crop(img, input_size=(640, 640), normalize_rgb: bool = False):
    import numpy as np
    from PIL import Image

    w, h = img.size
    scale = min(input_size[0] / h, input_size[1] / w)
    nw, nh = int(w * scale), int(h * scale)
    resized = img.resize((nw, nh), Image.BILINEAR)
    padded = Image.new("RGB", (input_size[1], input_size[0]), (114, 114, 114))
    padded.paste(resized, (0, 0))
    arr = np.asarray(padded, dtype=np.float32)
    if normalize_rgb:
        arr = (arr / 255.0).transpose(2, 0, 1)[None, ...]
    else:
        arr = arr[:, :, ::-1].transpose(2, 0, 1)[None, ...]
    return arr, scale


def decode_yolo11_outputs(outputs):
    import numpy as np

    # Ultralytics ONNX output shape: (1, 4 + num_classes, num_anchors) -> (num_anchors, 4 + num_classes)
    preds = outputs[0][0].T
    cls_scores = preds[:, 4:]
    raw_ids = cls_scores.argmax(axis=1)
    conf = cls_scores.max(axis=1)
    if cls_scores.shape[1] == 4:
        cls_ids = np.vectorize(lambda c: YOLO11_4CLASS_TO_COCO.get(int(c), -1))(raw_ids)
    else:
        cls_ids = raw_ids
    return preds[:, :4], cls_ids, conf


def decode_outputs(outputs, img_size=(640, 640)):
    import numpy as np

    preds = outputs[0][0]
    if np.max(np.abs(preds[:, :2])) >= 20.0:
        return preds
    grids, expanded_strides = [], []
    for s in (8, 16, 32):
        hs, ws = img_size[0] // s, img_size[1] // s
        xv, yv = np.meshgrid(np.arange(ws), np.arange(hs))
        grid = np.stack((xv, yv), 2).reshape(1, -1, 2)
        grids.append(grid)
        expanded_strides.append(np.full((*grid.shape[:2], 1), s))
    grids_arr = np.concatenate(grids, 1)[0]
    strides_arr = np.concatenate(expanded_strides, 1)[0]
    decoded = preds.copy()
    decoded[:, :2] = (decoded[:, :2] + grids_arr) * strides_arr
    decoded[:, 2:4] = np.exp(decoded[:, 2:4]) * strides_arr
    return decoded


def nms(boxes, scores, iou_thresh: float = 0.40) -> list[int]:
    import numpy as np

    if len(boxes) == 0:
        return []
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = (x2 - x1) * (y2 - y1)
    order = scores.argsort()[::-1]
    keep = []
    while order.size > 0:
        i = int(order[0])
        keep.append(i)
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        inter = np.maximum(0.0, xx2 - xx1) * np.maximum(0.0, yy2 - yy1)
        iou = inter / (areas[i] + areas[order[1:]] - inter + 1e-6)
        order = order[np.where(iou <= iou_thresh)[0] + 1]
    return keep


def _run_region_inference(sess, inp_name, out_name, fmt: str, img, region, W: int, H: int, conf_thresh: float, bike_conf_thresh: float):
    import numpy as np

    rx1, ry1, rx2, ry2 = region
    crop = img.crop((rx1, ry1, rx2, ry2))
    blob, scale = preprocess_crop(crop, normalize_rgb=(fmt != "yolox"))
    raw = sess.run([out_name], {inp_name: blob})

    if fmt == "yolo26_e2e":
        xyxy, cls_ids, conf = decode_yolo26_e2e_outputs(raw)
        is_veh = np.isin(cls_ids, list(VEHICLE_CLASSES.keys()))
        is_bike = (cls_ids == 3) & (conf >= bike_conf_thresh)
        is_other = (cls_ids != 3) & is_veh & (conf >= conf_thresh)
        mask = is_bike | is_other
        if not np.any(mask):
            return None
        boxes = xyxy[mask] / scale
    else:
        if fmt == "yolo11":
            xywh, cls_ids, conf = decode_yolo11_outputs(raw)
        else:
            preds = decode_outputs(raw)
            cls_scores = preds[:, 5:] * preds[:, 4:5]
            cls_ids = cls_scores.argmax(axis=1)
            conf = cls_scores.max(axis=1)
            xywh = preds[:, :4]
        is_veh = np.isin(cls_ids, list(VEHICLE_CLASSES.keys()))
        is_bike = (cls_ids == 3) & (conf >= bike_conf_thresh)
        is_other = (cls_ids != 3) & is_veh & (conf >= conf_thresh)
        mask = is_bike | is_other
        filt = xywh[mask]
        if not len(filt):
            return None
        cx, cy, bw, bh = filt[:, 0], filt[:, 1], filt[:, 2], filt[:, 3]
        boxes = np.stack([cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2], axis=1) / scale

    boxes[:, [0, 2]] += rx1
    boxes[:, [1, 3]] += ry1
    areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    valid = areas < (0.08 * W * H)
    if not np.any(valid):
        return None
    return boxes[valid], conf[mask][valid], cls_ids[mask][valid]


def detect_vehicles(
    sess,
    img,
    camera_id: str | None = None,
    conf_thresh: float = 0.25,
    bike_conf_thresh: float = 0.15,
    smart_zoom_min_hits: int = 8,
    max_smart_zoom_tiles: int = 2,
):
    import numpy as np

    inp_name = sess.get_inputs()[0].name
    out_name = sess.get_outputs()[0].name
    fmt = detect_onnx_format(sess)
    W, H = img.size
    regions = build_camera_tiles(camera_id, W, H)

    all_boxes, all_scores, all_cls = [], [], []
    dense_tiles: list[tuple[int, tuple[int, int, int, int]]] = []

    # Pass 1: Full frame + per-camera calibrated road-zone tiles
    for idx, region in enumerate(regions):
        res = _run_region_inference(sess, inp_name, out_name, fmt, img, region, W, H, conf_thresh, bike_conf_thresh)
        if res is None:
            continue
        b, s, c = res
        all_boxes.append(b)
        all_scores.append(s)
        all_cls.append(c)
        if idx > 0 and len(b) >= smart_zoom_min_hits:
            dense_tiles.append((len(b), region))

    # Pass 2 (Adaptive Smart Zoom): Auto super-zoom into the busiest jammed tiles (2x2 sub-crops)
    dense_tiles.sort(key=lambda item: item[0], reverse=True)
    for _, busy_region in dense_tiles[:max_smart_zoom_tiles]:
        for sub_region in split_smart_zoom_subtiles(*busy_region):
            res = _run_region_inference(sess, inp_name, out_name, fmt, img, sub_region, W, H, conf_thresh, bike_conf_thresh)
            if res is not None:
                b, s, c = res
                all_boxes.append(b)
                all_scores.append(s)
                all_cls.append(c)

    if not all_boxes:
        return np.empty((0, 4)), np.empty((0,)), np.empty((0,), dtype=int)
    boxes = np.concatenate(all_boxes, axis=0)
    scores = np.concatenate(all_scores, axis=0)
    clss = np.concatenate(all_cls, axis=0)
    keep = nms(boxes, scores, 0.42)
    return boxes[keep], scores[keep], clss[keep]


# Dedicated elevated motorcycle viaduct inner road deck on Camera 2702 (Woodlands -> Towards JB),
# inset inside the concrete parapet walls. Compared against the adjacent BKE road deck in the same
# frame using 24/7 local bright-headlight pinpoint peaks (Singapore motorcycles run headlights 24/7).
WOODLANDS_2702_BIKE_VIADUCT = [
    (1110, 425),
    (1240, 465),
    (1830, 960),
    (1745, 1005),
    (1195, 505),
    (1090, 445),
]
WOODLANDS_2702_REF_ROAD = [
    (340, 420),
    (490, 420),
    (510, 880),
    (340, 880),
]


def estimate_2702_bike_viaduct_count(img) -> int:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter

    W, H = img.size
    if W < 320 or H < 200:
        return 0
    sx, sy = W / 1920.0, H / 1069.0

    def poly_mask(pts):
        m = Image.new("L", (W, H), 0)
        ImageDraw.Draw(m).polygon([(int(round(x * sx)), int(round(y * sy))) for x, y in pts], fill=255)
        return np.asarray(m) > 0

    deck_roi = poly_mask(WOODLANDS_2702_BIKE_VIADUCT)
    ref_roi = poly_mask(WOODLANDS_2702_REF_ROAD)
    if not np.any(deck_roi) or not np.any(ref_roi):
        return 0

    gray = img.convert("L")
    arr = np.asarray(gray, dtype=np.float32)
    blur = np.asarray(gray.filter(ImageFilter.BoxBlur(4)), dtype=np.float32)
    diff = arr - blur

    # Signal 1: Local bright pinpoint peaks (motorcycle headlights standing out strongly at dusk/night)
    peaks = (diff >= 24.0) & (arr >= 140.0)
    deck_ratio = float(np.mean(peaks[deck_roi]))
    ref_ratio = float(np.mean(peaks[ref_roi]))
    excess = deck_ratio - ref_ratio
    est_peaks = 0
    if excess > 0.025 and deck_ratio > 0.065:
        est_peaks = int(round(((excess - 0.025) / 0.055) * 145.0))

    # Signal 2: High-frequency helmet/bike clutter vs smooth BKE reference road (captures packed overcast/daytime queues)
    tex = np.abs(diff) >= 14.0
    deck_tex = float(np.mean(tex[deck_roi]))
    ref_tex = float(np.mean(tex[ref_roi]))
    tex_excess = deck_tex - ref_tex
    est_tex = 0
    if tex_excess > 0.07 and deck_tex > 0.18:
        est_tex = int(round(((tex_excess - 0.07) / 0.14) * 195.0))

    return max(0, min(240, max(est_peaks, est_tex)))


# Dedicated right-side motorcycle queue lane on Camera 4713 (Tuas Outbound -> Towards JB),
# compared against the smooth left AYE carriageway in the same frame.
TUAS_4713_BIKE_LANE = [
    (1450, 325),
    (1540, 325),
    (1840, 560),
    (1740, 610),
    (1440, 415),
]
TUAS_4713_REF_ROAD = [
    (250, 520),
    (680, 400),
    (720, 530),
    (280, 670),
]


def estimate_4713_bike_lane_count(img) -> int:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter

    W, H = img.size
    if W < 320 or H < 200:
        return 0
    sx, sy = W / 1920.0, H / 1069.0

    def poly_mask(pts):
        m = Image.new("L", (W, H), 0)
        ImageDraw.Draw(m).polygon([(int(round(x * sx)), int(round(y * sy))) for x, y in pts], fill=255)
        return np.asarray(m) > 0

    deck_roi = poly_mask(TUAS_4713_BIKE_LANE)
    ref_roi = poly_mask(TUAS_4713_REF_ROAD)
    if not np.any(deck_roi) or not np.any(ref_roi):
        return 0

    gray = img.convert("L")
    arr = np.asarray(gray, dtype=np.float32)
    blur = np.asarray(gray.filter(ImageFilter.BoxBlur(4)), dtype=np.float32)
    tex = np.abs(arr - blur) >= 14.0
    deck_tex = float(np.mean(tex[deck_roi]))
    ref_tex = float(np.mean(tex[ref_roi]))
    tex_excess = deck_tex - ref_tex

    # Strictly above empty-lane parapet baseline (~0.19) to avoid false positives when only cars are queued
    if tex_excess <= 0.22 or deck_tex <= 0.44:
        return 0
    est = int(round(((tex_excess - 0.22) / 0.17) * 140.0))
    return max(0, min(180, est))


TUAS_4713_VIADUCT_DECK = [
    (1260, 140),
    (1910, 60),
    (1910, 220),
    (1780, 560),
    (1560, 610),
    (1240, 520),
    (1250, 320),
]


def has_4713_viaduct_glare(img) -> bool:
    """Reject glare-obscured outbound frames; luminance cannot count distinct vehicles."""
    import numpy as np
    from PIL import Image, ImageDraw

    W, H = img.size
    if W < 320 or H < 200:
        return False
    sx, sy = W / 1920.0, H / 1069.0

    def poly_mask(pts):
        m = Image.new("L", (W, H), 0)
        ImageDraw.Draw(m).polygon([(int(round(x * sx)), int(round(y * sy))) for x, y in pts], fill=255)
        return np.asarray(m) > 0

    deck_roi = poly_mask(TUAS_4713_VIADUCT_DECK)
    ref_roi = poly_mask(TUAS_4713_REF_ROAD)
    if not np.any(deck_roi) or not np.any(ref_roi):
        return False

    gray = np.asarray(img.convert("L"), dtype=np.float32)
    ref_bright = float(np.mean(gray[ref_roi] >= 205.0))
    if ref_bright >= 0.08:
        return False
    deck_bright = float(np.mean(gray[deck_roi] >= 205.0))
    return deck_bright - ref_bright > 0.04


def analyze_checkpoint_group(sess, cameras: list[dict], save_samples_dir: Path | None = None) -> dict:
    from PIL import Image

    totals = {"car": 0, "motorcycle": 0, "bus": 0, "truck": 0}
    directions = {"towards_jb": 0, "towards_sg": 0}
    weighted_jb = 0.0
    weighted_sg = 0.0
    cam_summaries = []
    jb_count_reason = None

    for cam in cameras:
        cid = str(cam.get("camera_id", ""))
        url = cam.get("image")
        if not url:
            continue
        try:
            resp = requests.get(url, timeout=20)
            resp.raise_for_status()
            img = Image.open(io.BytesIO(resp.content)).convert("RGB")
            if save_samples_dir is not None:
                save_samples_dir.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now(SGT).strftime("%Y%m%d_%H%M%S")
                img.save(save_samples_dir / f"cam_{cid}_{stamp}.jpg", quality=92)
        except Exception as exc:
            cam_summaries.append({"camera_id": cid, "error": str(exc)})
            continue

        if cid == "4713" and has_4713_viaduct_glare(img):
            jb_count_reason = "glare"
            cam_summaries.append({
                "camera_id": cid,
                "label": CAMERA_ZONES[cid]["name"],
                "timestamp": cam.get("timestamp"),
                "count_quality": "glare",
                "total_vehicles": None,
                "towards_jb": None,
                "towards_sg": None,
                "counts": None,
            })
            continue

        W, H = img.size
        boxes, _, clss = detect_vehicles(sess, img, camera_id=cid)
        cam_counts = {"car": 0, "motorcycle": 0, "bus": 0, "truck": 0}
        cam_dir = {"towards_jb": 0, "towards_sg": 0}
        contraflow_override = detect_4703_contraflow(img, cam.get("timestamp")) if cid == "4703" else None

        for box, cls_id in zip(boxes, clss):
            cx = float((box[0] + box[2]) / 2.0)
            cy = float((box[1] + box[3]) / 2.0)
            direction = classify_direction(cid, cx, cy, W, H, cam.get("timestamp"), contraflow_active=contraflow_override)
            if direction == "ignored":
                continue
            label = VEHICLE_CLASSES[int(cls_id)]
            weight = 0.5 if label == "motorcycle" else (2.0 if label in ("bus", "truck") else 1.0)
            cam_counts[label] += 1
            totals[label] += 1
            if direction in cam_dir:
                cam_dir[direction] += 1
                directions[direction] += 1
                if direction == "towards_jb":
                    weighted_jb += weight
                else:
                    weighted_sg += weight

        if cid == "2702":
            viaduct_bikes = estimate_2702_bike_viaduct_count(img)
            if viaduct_bikes > cam_counts["motorcycle"]:
                extra_bikes = viaduct_bikes - cam_counts["motorcycle"]
                cam_counts["motorcycle"] += extra_bikes
                totals["motorcycle"] += extra_bikes
                cam_dir["towards_jb"] += extra_bikes
                directions["towards_jb"] += extra_bikes
                weighted_jb += 0.5 * extra_bikes
        elif cid == "4713":
            lane_bikes = estimate_4713_bike_lane_count(img)
            if lane_bikes > cam_counts["motorcycle"]:
                extra_bikes = lane_bikes - cam_counts["motorcycle"]
                cam_counts["motorcycle"] += extra_bikes
                totals["motorcycle"] += extra_bikes
                cam_dir["towards_jb"] += extra_bikes
                directions["towards_jb"] += extra_bikes
                weighted_jb += 0.5 * extra_bikes

        cam_summaries.append({
            "camera_id": cid,
            "label": CAMERA_ZONES.get(cid, {}).get("name", f"Camera {cid}"),
            "timestamp": cam.get("timestamp"),
            "count_quality": "available",
            "total_vehicles": sum(cam_counts.values()),
            "towards_jb": cam_dir["towards_jb"],
            "towards_sg": cam_dir["towards_sg"],
            "counts": cam_counts,
        })

    if not any(cam.get("count_quality") == "available" for cam in cam_summaries):
        return {
            "status": "Unavailable", "towards_jb_status": "Unavailable", "towards_sg_status": "Unavailable",
            "towards_jb_count_reason": jb_count_reason, "total_vehicles": None, "weighted_load": None,
            "towards_jb": None, "towards_sg": None, "counts": None, "cameras": cam_summaries,
        }

    weighted_total = totals["car"] + 0.5 * totals["motorcycle"] + 2.0 * (totals["bus"] + totals["truck"])
    jb_status = load_level(weighted_jb, smooth_max=15.0, moderate_max=27.0)
    sg_status = load_level(weighted_sg, smooth_max=15.0, moderate_max=27.0)
    return {
        "status": "Partial" if jb_count_reason else load_level(max(weighted_jb, weighted_sg), smooth_max=15.0, moderate_max=27.0),
        "towards_jb_status": "Unavailable" if jb_count_reason else jb_status,
        "towards_sg_status": sg_status,
        "towards_jb_count_reason": jb_count_reason,
        "total_vehicles": None if jb_count_reason else sum(totals.values()),
        "weighted_load": None if jb_count_reason else round(weighted_total, 1),
        "towards_jb": None if jb_count_reason else directions["towards_jb"],
        "towards_sg": directions["towards_sg"],
        "counts": None if jb_count_reason else totals,
        "cameras": cam_summaries,
    }


def compute_hourly_averages(snapshots: list[dict]) -> dict:
    buckets: dict[str, dict] = {}
    for snap in snapshots:
        ts = snap.get("timestamp_sgt")
        if not ts:
            continue
        try:
            dt = datetime.fromisoformat(ts)
        except ValueError:
            continue
        key = f"{dt.strftime('%a')}-{dt.hour:02d}"
        entry = buckets.setdefault(
            key,
            {"day": dt.strftime("%a"), "hour": dt.hour, "samples": 0, "woodlands": [], "tuas": []},
        )
        entry["samples"] += 1
        for route in ("woodlands", "tuas"):
            load = snap.get(f"{route}_load")
            if isinstance(load, (int, float)):
                entry[route].append(load)

    summary = []
    for item in buckets.values():
        summary.append({
            "day": item["day"],
            "hour": item["hour"],
            "samples": item["samples"],
            **{
                f"{route}_avg_load": round(sum(item[route]) / len(item[route]), 1) if item[route] else None
                for route in ("woodlands", "tuas")
            },
        })
    return {"by_day_hour": summary}


def update_history(traffic: dict) -> dict:
    existing = {"snapshots": []}
    if HISTORY_FILE.exists():
        try:
            existing = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        except Exception:
            existing = {"snapshots": []}

    snapshots = existing.get("snapshots") if isinstance(existing.get("snapshots"), list) else []
    now_sgt = datetime.now(SGT)
    snap = {
        "timestamp_sgt": now_sgt.isoformat(),
        "woodlands_status": traffic["woodlands"]["status"],
        "woodlands_vehicles": traffic["woodlands"]["total_vehicles"],
        "woodlands_load": traffic["woodlands"]["weighted_load"],
        "woodlands_to_jb": traffic["woodlands"]["towards_jb"],
        "woodlands_to_sg": traffic["woodlands"]["towards_sg"],
        "tuas_status": traffic["tuas"]["status"],
        "tuas_vehicles": traffic["tuas"]["total_vehicles"],
        "tuas_load": traffic["tuas"]["weighted_load"],
        "tuas_to_jb": traffic["tuas"]["towards_jb"],
        "tuas_to_sg": traffic["tuas"]["towards_sg"],
    }
    snapshots.append(snap)
    snapshots = snapshots[-MAX_HISTORY_ENTRIES:]

    history = {
        "model": "YOLOX-M ONNX (road-zone SAHI tiled detection)",
        "last_updated": traffic["last_updated"],
        "snapshot_count": len(snapshots),
        "snapshots": snapshots,
        **compute_hourly_averages(snapshots),
    }
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_FILE.write_text(json.dumps(history, indent=2), encoding="utf-8")
    return history


def select_dashboard_cameras(cameras: list[dict], location_key: str) -> list[dict]:
    wanted = DASHBOARD_CAMERA_IDS.get(location_key, [])
    by_id = {str(cam.get("camera_id", "")): cam for cam in cameras}
    selected = [by_id[cid] for cid in wanted if cid in by_id]
    return selected if selected else cameras[:2]


def main() -> None:
    import onnxruntime as ort

    parser = argparse.ArgumentParser(description="Analyze LTA checkpoint cameras with YOLOX-M ONNX.")
    parser.add_argument(
        "--save-samples",
        type=Path,
        default=None,
        help="Optional directory to archive raw camera frames for Colab distillation/fine-tuning.",
    )
    args = parser.parse_args()

    if not CHECKPOINTS_FILE.exists():
        raise FileNotFoundError(f"Missing {CHECKPOINTS_FILE}")
    checkpoints = json.loads(CHECKPOINTS_FILE.read_text(encoding="utf-8"))

    model_path = ensure_model()
    sess = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])

    now_utc = datetime.now(timezone.utc)
    woodlands = analyze_checkpoint_group(
        sess,
        select_dashboard_cameras(checkpoints.get("woodlands", []), "woodlands"),
        save_samples_dir=args.save_samples,
    )
    tuas = analyze_checkpoint_group(
        sess,
        select_dashboard_cameras(checkpoints.get("tuas", []), "tuas"),
        save_samples_dir=args.save_samples,
    )

    model_label = (
        f"Custom Distilled ONNX ({model_path.name})"
        if model_path.name != MODEL_PATH.name
        else "YOLOX-M ONNX (road-zone SAHI tiled detection)"
    )
    traffic = {
        "model": model_label,
        "source_name": checkpoints.get("source_name", "LTA / data.gov.sg"),
        "last_updated": now_utc.isoformat(),
        "note": "AI counts visible vehicles on public LTA approach cameras. Actual immigration counter queues inside the complex may differ.",
        "woodlands": woodlands,
        "tuas": tuas,
    }
    TRAFFIC_FILE.parent.mkdir(parents=True, exist_ok=True)
    TRAFFIC_FILE.write_text(json.dumps(traffic, indent=2), encoding="utf-8")
    history = update_history(traffic)

    print(
        f"AI Traffic -> Woodlands: {woodlands['status']} ({woodlands['total_vehicles']} vehicles, "
        f"JB:{woodlands['towards_jb']} SG:{woodlands['towards_sg']}) | "
        f"Tuas: {tuas['status']} ({tuas['total_vehicles']} vehicles, "
        f"JB:{tuas['towards_jb']} SG:{tuas['towards_sg']}) | History samples: {history['snapshot_count']}"
    )


if __name__ == "__main__":
    main()
