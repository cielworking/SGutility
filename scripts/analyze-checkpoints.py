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
import re
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

BASE_DIR = Path(__file__).resolve().parents[1]
CHECKPOINTS_FILE = BASE_DIR / "data" / "checkpoints.json"
TRAFFIC_FILE = BASE_DIR / "data" / "checkpoint-traffic.json"
HISTORY_FILE = BASE_DIR / "data" / "checkpoint-history.json"
CUSTOM_MODEL_PATH = BASE_DIR / ".cache" / "models" / "sgalerts_custom.onnx"
MODEL_PATH = BASE_DIR / ".cache" / "models" / "dfine_l.onnx"
MODEL_URL = "https://huggingface.co/onnx-community/dfine_l_coco-ONNX/resolve/main/onnx/model.onnx"
LEGACY_MODEL_PATH = BASE_DIR / ".cache" / "models" / "yolox_m.onnx"

SGT = timezone(timedelta(hours=8), name="SGT")
VEHICLE_CLASSES = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
MAX_HISTORY_ENTRIES = 2880  # ~30 days (4 weeks) at 15-minute cadence
DASHBOARD_CAMERA_IDS = {
    "woodlands": ["2701", "2702"],
    "tuas": ["4703", "4713"],
}

# Direction polygons in 768x432 camera pixel space for the 2 dashboard cameras per checkpoint.
# Detections outside all road polygons (trees, sea reflections, distant buildings) are ignored.
LANES = json.loads(Path(__file__).with_name("checkpoint-lanes.json").read_text())
LABELS = {"2701": "Causeway", "2702": "Woodlands BKE", "4703": "Second Link", "4713": "Johor approach"}
FRAME_LIMIT = 30 * 60


def frame_time(stamp):
    dt = datetime.fromisoformat(stamp)
    if dt.tzinfo is None:
        raise ValueError("Frame has no timezone")
    return dt.astimezone(SGT)


def fresh(stamp):
    try:
        age = (datetime.now(SGT) - frame_time(stamp)).total_seconds()
        return 0 <= age < FRAME_LIMIT
    except (ValueError, TypeError, OverflowError):
        return False


def is_night(stamp):
    return not 7 <= frame_time(stamp).hour < 19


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
    if camera_id == "4703" and (contraflow_active if contraflow_active is not None else iso_ts and is_tuas_contraflow(iso_ts)):
        return "ignored"
    x, y = cx * 768 / width, cy * 432 / height
    config = LANES.get(camera_id)
    if not config or any(l <= x <= r and t <= y <= b for l, t, r, b in config["exclude"]):
        return "ignored"
    for direction, polygons in config["lanes"].items():
        if any(point_in_polygon(x, y, poly) for poly in polygons):
            return direction
    return "ignored"


def load_level(weighted_score: float, smooth_max: float = 25.0, moderate_max: float = 45.0) -> str:
    if weighted_score <= smooth_max:
        return "Smooth"
    if weighted_score <= moderate_max:
        return "Moderate"
    return "Heavy"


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
        print(f"Downloading D-FINE-L ONNX (Apache-2.0) to {MODEL_PATH}...")
        req = urllib.request.Request(MODEL_URL, headers={"User-Agent": "sgalerts-ci/1.0"})
        with urllib.request.urlopen(req, timeout=180) as resp, MODEL_PATH.open("wb") as fp:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                fp.write(chunk)
    return MODEL_PATH


def build_camera_tiles(camera_id: str | None, width: int, height: int) -> list[tuple[int, int, int, int]]:
    regions: list[tuple[int, int, int, int]] = [(0, 0, width, height)]
    if width < 640 or height < 640:
        return regions
    preset = LANES.get(camera_id, {}).get("tiles")
    if preset:
        sx, sy = width / 768.0, height / 432.0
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
    """Detect ONNX output layout: 'dfine' (logits+pred_boxes), 'yolo26_e2e' (1, N, 6), 'yolo11' (1, 4+C, N), or 'yolox'."""
    out_names = {o.name for o in sess.get_outputs()}
    if "logits" in out_names and "pred_boxes" in out_names:
        return "dfine"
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
    from PIL import Image

    rx1, ry1, rx2, ry2 = region
    crop = img.crop((rx1, ry1, rx2, ry2))
    if fmt == "dfine":
        cw, ch = crop.size
        arr = np.asarray(crop.resize((640, 640), Image.BILINEAR), dtype=np.float32) / 255.0
        blob = arr.transpose(2, 0, 1)[None, ...]
        out_names = [o.name for o in sess.get_outputs()]
        outs = dict(zip(out_names, sess.run(out_names, {inp_name: blob})))
        logits = outs["logits"][0]
        probs = 1.0 / (1.0 + np.exp(-np.clip(logits, -30.0, 30.0)))
        boxes_n = outs["pred_boxes"][0]
        cls_ids = probs.argmax(axis=1)
        conf = probs.max(axis=1)
        dfine_thresh = max(conf_thresh, 0.35)
        dfine_bike_thresh = max(bike_conf_thresh, 0.25)
        is_veh = np.isin(cls_ids, list(VEHICLE_CLASSES.keys()))
        is_bike = (cls_ids == 3) & (conf >= dfine_bike_thresh)
        is_other = (cls_ids != 3) & is_veh & (conf >= dfine_thresh)
        mask = is_bike | is_other
        if not np.any(mask):
            return None
        b = boxes_n[mask]
        cx, cy, bw, bh = b[:, 0] * cw, b[:, 1] * ch, b[:, 2] * cw, b[:, 3] * ch
        boxes = np.stack([cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2], axis=1)
        boxes[:, [0, 2]] += rx1
        boxes[:, [1, 3]] += ry1
        areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
        valid = areas < (0.08 * W * H)
        if not np.any(valid):
            return None
        return boxes[valid], conf[mask][valid], cls_ids[mask][valid]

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
    conf_thresh: float = 0.20,
    bike_conf_thresh: float = 0.17,
):
    import numpy as np

    inp_name = sess.get_inputs()[0].name
    out_name = sess.get_outputs()[0].name
    fmt = detect_onnx_format(sess)
    W, H = img.size
    all_boxes, all_scores, all_cls = [], [], []
    for region in build_camera_tiles(camera_id, W, H):
        result = _run_region_inference(sess, inp_name, out_name, fmt, img, region, W, H, conf_thresh, bike_conf_thresh)
        if result is None:
            continue
        boxes, scores, classes = result
        # Reject clipped fragments before cross-scale NMS.
        valid = np.all(boxes[:, 2:] - boxes[:, :2] >= 6, axis=1)
        for i, (edge, outer) in enumerate(zip(region, (0, 0, W, H))):
            if edge != outer:
                valid &= np.abs(boxes[:, i] - edge) >= 3
        if valid.any():
            all_boxes.append(boxes[valid])
            all_scores.append(scores[valid])
            all_cls.append(classes[valid])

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


# Far upper-right Singapore-bound carriageway on Camera 2701 (1920x1080 space),
# where night-time headlight bloom causes COCO detectors to miss densely packed distant cars.
WOODLANDS_2701_FAR_SG = [
    (1460, 480),
    (1920, 270),
    (1920, 415),
    (1540, 610),
]

# Camera 2702 (Woodlands BKE -> Towards JB) upper curve (1920x1080 space) compared against the
# static concrete building wall on the upper-right (zero moving cars, buses, or traffic lights).
# At night, headlight bloom causes COCO detectors to miss dozens of packed cars (and dark-roofed
# buses can fill the lower ramp); comparing bright headlight fraction (>= 200) separates real
# gridlock (diff ~0.14-0.20) from empty/blank frames (diff <= 0.026) with a 5x-8x margin.
WOODLANDS_2702_UPPER_CURVE = [(445, 0), (540, 0), (620, 260), (490, 260)]
WOODLANDS_2702_WALL_REF = [(1050, 150), (1580, 150), (1580, 320), (1050, 320)]


def has_2702_night_jb_jam(img) -> bool:
    import numpy as np
    from PIL import Image, ImageDraw

    W, H = img.size
    if W < 320 or H < 200:
        return False
    sx, sy = W / 1920.0, H / 1080.0

    def b200(pts):
        m = Image.new("L", (W, H), 0)
        ImageDraw.Draw(m).polygon([(int(round(x * sx)), int(round(y * sy))) for x, y in pts], fill=255)
        roi = np.asarray(m) > 0
        if not np.any(roi):
            return 0.0
        return float((g[roi] >= 200.0).mean())

    g = np.asarray(img.convert("L"), dtype=np.float32)
    up_b = b200(WOODLANDS_2702_UPPER_CURVE)
    wall_b = b200(WOODLANDS_2702_WALL_REF)
    if wall_b >= 0.04:
        return False
    return up_b >= 0.09 and (up_b - wall_b) >= 0.07


def estimate_2701_far_sg_queue(img) -> int:
    import numpy as np
    from PIL import Image, ImageDraw

    W, H = img.size
    if W < 320 or H < 200:
        return 0
    sx, sy = W / 1920.0, H / 1080.0
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).polygon([(int(round(x * sx)), int(round(y * sy))) for x, y in WOODLANDS_2701_FAR_SG], fill=255)
    roi = np.asarray(m) > 0
    if not np.any(roi):
        return 0
    g = np.asarray(img.convert("L"), dtype=np.float32)
    mean_val = float(g[roi].mean())
    b200 = float((g[roi] >= 200.0).mean())
    if mean_val < 130.0 or b200 < 0.045:
        return 0
    return max(0, min(55, int(round((b200 - 0.025) * 600.0))))


def estimate_4713_night_queue(img) -> int:
    import numpy as np
    from PIL import Image, ImageDraw

    W, H = img.size
    if W < 320 or H < 200:
        return 0
    sx, sy = W / 1920.0, H / 1080.0

    def pmask(pts):
        m = Image.new("L", (W, H), 0)
        ImageDraw.Draw(m).polygon([(int(round(x * sx)), int(round(y * sy))) for x, y in pts], fill=255)
        return np.asarray(m) > 0

    dk = pmask(TUAS_4713_VIADUCT_DECK)
    rf = pmask(TUAS_4713_REF_ROAD)
    if not np.any(dk) or not np.any(rf):
        return 0
    g = np.asarray(img.convert("L"), dtype=np.float32)
    excess = float(g[dk].mean() - g[rf].mean())
    b200 = float((g[dk] >= 200.0).mean())
    ref_b200 = float((g[rf] >= 200.0).mean())
    # Requires strong contrast against the adjacent dark AYE road (0 on blank/uniform frames).
    if excess < 30.0 or (b200 - ref_b200) < 0.020:
        return 0
    return max(0, min(90, int(round(30.0 + (b200 - 0.020) * 1000.0))))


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


def has_4713_viaduct_glare(img, night=True) -> bool:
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
    if not night:
        return float(np.mean(gray[deck_roi] >= 235.0)) > .42
    # Require genuinely blown-out headlight glare (>= 235), not normal floodlit concrete/road markings (205-225).
    ref_bright = float(np.mean(gray[ref_roi] >= 235.0))
    if ref_bright >= 0.08:
        return False
    deck_bright = float(np.mean(gray[deck_roi] >= 235.0))
    return deck_bright >= 0.06 and (deck_bright - ref_bright) > 0.045


COUNTABLE = ("Low", "Medium", "Heavy", "Smooth", "Moderate")
DIRECTIONS = ("towards_jb", "towards_sg")


def lane_pixels(img, cid, direction, night):
    import numpy as np
    from PIL import Image, ImageDraw

    lane = Image.new("L", (768, 432))
    draw = ImageDraw.Draw(lane)
    for poly in LANES[cid]["lanes"][direction]:
        draw.polygon([tuple(p) for p in poly], fill=1)
    for rect in LANES[cid]["exclude"]:
        draw.rectangle(rect, fill=0)
    if cid == "2702" and direction == "towards_jb":
        draw.polygon(BKE_BIKE_STRIP, fill=0)
        # Exclude the full separate motorcycle viaduct from the car-lane denominator
        # so packed BKE/Causeway car ramps are not diluted down to Low/Medium.
        draw.polygon([(int(round(px / 2.5)), int(round(py / 2.5))) for px, py in WOODLANDS_2702_BIKE_VIADUCT], fill=0)
    if cid == "4713":
        draw.rectangle((0, 300, 767, 431), fill=0)  # separate bike strip
    if night:
        draw.rectangle((0, 0, 89, 15), fill=0)  # LTA watermark
    mask = np.asarray(lane) > 0
    gray = np.asarray(img.convert("L").resize(lane.size))
    axis = np.indices(mask.shape)[1 if cid in ("2701", "4703") else 0]
    bins = np.linspace(axis[mask].min(), axis[mask].max() + 1, 9)
    return gray, mask, axis, bins


def light_fractions(gray, mask, axis, bins):
    """Require broad lane coverage and a dark control patch outside the approach."""
    import numpy as np
    if np.median(gray[30:130, 300:400]) >= 150:
        return np.zeros(len(bins) - 1)
    area = np.histogram(axis[mask], bins)[0]
    bright = np.histogram(axis[mask & (gray >= 205)], bins)[0]
    return bright / np.maximum(area, 1)


def persistent_lights(gray, mask, axis, bins, threshold):
    return (light_fractions(gray, mask, axis, bins) >= threshold).sum() >= 6


def sustained_glare(img):
    return persistent_lights(*lane_pixels(img, "4713", "towards_jb", True), .30)


def lane_status(img, cid, direction, boxes, night):
    import numpy as np
    from PIL import Image, ImageDraw

    gray, mask, axis, bins = lane_pixels(img, cid, direction, night)
    pixels = gray[mask]
    if not pixels.size or (pixels < 30).mean() >= .66 or (pixels > 240).mean() >= .42 or pixels.std() <= 11:
        return "Uncertain"

    # Union coverage in eight longitudinal bands, independent of duplicate boxes.
    stream = False
    if night and not (cid == "2702" and direction == "towards_sg"):
        # The BKE exit faces away. White highlights there are not approaching traffic.
        fractions = light_fractions(gray, mask, axis, bins)
        sustained = (fractions >= .035).sum() >= 6
        lights = np.histogram(axis[mask & (gray > 240)], bins)[0]
        if cid == "4703":
            # On wet pavement a few large reflections can span several bands.
            # Ignore the distant merge. Require four consecutive lit sections
            # plus independent detections before raising the SG floor to Moderate.
            if direction == "towards_sg" and len(boxes) >= 7:
                stream = any(all(fractions[i:i+4] >= .03) for i in range(1, 5))
            if sustained and len(boxes) < 10 and not stream:
                return "Queue likely"
        elif (lights >= 25).sum() >= 6:
            return "Heavy" if sustained and len(boxes) >= 30 else "Queue likely"
        if not boxes and lights.max() > 80:
            return "Uncertain"
    paint = Image.new("L", (768, 432))
    drawer = ImageDraw.Draw(paint)
    for box in boxes:
        drawer.rectangle(box, fill=1)
    covered = np.histogram(axis[mask & (np.asarray(paint) > 0)], bins)[0]
    density = covered / np.maximum(1, np.histogram(axis[mask], bins)[0])
    dense = (density >= .30).sum()
    # Long trucks span several sections even on a freely moving bridge.
    if dense >= 5 and len(boxes) >= 16:
        return "Heavy"
    return "Moderate" if stream or (dense >= 3 and len(boxes) >= 8) else "Smooth"


def camera_result(cid, stamp, statuses, found, reason=None):
    known = all(status in COUNTABLE for status in statuses.values())
    counts = {label: 0 for label in VEHICLE_CLASSES.values()}
    result = dict(camera_id=cid, label=LABELS[cid], timestamp=stamp,
                  count_quality=reason or ("available" if known else "limited"),
                  total_vehicles=len(found) if known else None, counts=counts if known else None)
    for direction, status in statuses.items():
        result[direction + "_status"] = status
        result[direction + "_bike_status"] = "Uncertain"
        result[direction] = sum(d == direction for d, _ in found) if status in COUNTABLE else None
    for _, cls in found:
        counts[VEHICLE_CLASSES[cls]] += 1
    return result


# Auxiliary 4703 crops in half-resolution (960 x 540) x, y, width, height.
BRIDGE_CROPS = (
    (0, 0, 214, 122), (103, 0, 232, 155), (204, 20, 229, 165), (302, 2, 214, 155),
    (344, 94, 232, 176), (478, 85, 226, 200), (555, 154, 224, 202), (645, 76, 315, 205),
    (618, 216, 216, 180), (468, 305, 242, 192), (188, 367, 235, 170), (0, 385, 277, 155),
    (0, 0, 350, 172), (113, 0, 300, 161), (240, 0, 375, 210), (65, 0, 144, 82), (330, 25, 126, 87),
)


def rider_crops(sess, img):
    """YOLOX only. Keep rider proposals for corroboration, never count a person alone."""
    import numpy as np
    from PIL import ImageOps

    rows = []
    name = sess.get_inputs()[0].name
    for x, y, w, h in BRIDGE_CROPS:
        crop = img.crop((2*x, 2*y, 2*(x+w), 2*(y+h)))
        for view in (crop, ImageOps.autocontrast(crop, cutoff=1)):
            blob, scale = preprocess_crop(view)
            pred = decode_outputs(sess.run(None, {name: blob}))
            scores = pred[:, 4, None] * pred[:, 5:]
            ids = scores.argmax(1)
            conf = scores.max(1)
            for n in np.flatnonzero(np.isin(ids, [0, 3]) & (conf >= .12)):
                cx, cy, bw, bh = pred[n, :4] / scale
                box = np.array([cx-bw/2, cy-bh/2, cx+bw/2, cy+bh/2])
                if min(box[0], box[1], 2*w-box[2], 2*h-box[3]) >= 3:
                    rows.append(((box + [2*x, 2*y]*2).tolist(), float(conf[n]), int(ids[n])))
    return sorted(rows, key=lambda row: -row[1])


def lamp_clusters(mask):
    """Eight-connected light patches. Skip washed-out regions and bound matching work."""
    import numpy as np

    if mask.sum() > 18000:
        return []
    clusters = []
    for y, x in zip(*np.where(mask)):
        if not mask[y, x]:
            continue
        stack = [(y, x)]
        mask[y, x] = False
        xs, ys = [], []
        while stack:
            j, i = stack.pop()
            xs.append(i)
            ys.append(j)
            for v in range(max(j-1, 0), min(j+2, mask.shape[0])):
                for u in range(max(i-1, 0), min(i+2, mask.shape[1])):
                    if mask[v, u]:
                        stack.append((v, u))
                        mask[v, u] = False
        if len(xs) >= 4:
            clusters.append((int(np.mean(xs)), int(np.mean(ys)), len(xs),
                             max(xs)-min(xs)+1, max(ys)-min(ys)+1))
    return sorted(clusters, key=lambda p: -p[2])[:160]


# Coordinates use the same 768 x 432 projection as the detection zones.
# The flyover also carries cars. Only its outer strip is motorcycle traffic.
BKE_BIKE_STRIP = [(481, 170), (506, 182), (694, 341), (725, 375),
                  (700, 375), (577, 261), (521, 207)]


def bke_lamps(img, direction, cars):
    """Independent light positions, never added to vehicle counts."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter

    inbound = direction == "towards_sg"
    poly = LANES["2702"]["lanes"][direction][0] if inbound else BKE_BIKE_STRIP
    mask = Image.new("L", (768, 432))
    draw = ImageDraw.Draw(mask)
    draw.polygon([tuple(p) for p in poly], fill=1)
    for rect in LANES["2702"]["exclude"]:
        draw.rectangle(rect, fill=0)
    for x, y, u, v in cars:
        draw.rectangle((x-1, y, u+1, v+2), fill=0)
    roi = np.asarray(mask.resize(img.size, Image.Resampling.NEAREST)) > 0
    # Use the local pavement as a reference so markings, glare and long wet
    # reflections cannot turn an entire illuminated strip into bike traffic.
    gray = img.convert("L")
    road = np.asarray(gray.filter(ImageFilter.BoxBlur(10)), dtype=int)
    r, g, b = np.asarray(img, dtype=int).transpose(2, 0, 1)
    core = ((r > 205) & (r-g > 20) & (r-b > 10) if inbound else
            (np.minimum(np.minimum(r, g), b) > 212))
    lamps = lamp_clusters(roi & core & (r-road > 55))
    points = []
    for x, y, area, w, h in lamps:
        if max(w, h) > 18 or h > 2*w or w > 2*h or area < .35*w*h:
            continue
        patch = np.asarray(gray.crop((x-7, y-10, x+8, y+5)))
        if (patch < road[y, x]-24).mean() < .10:
            continue
        # Paired tail lamps are likely a car. Collapse halos and reflections.
        if inbound and any(6 <= abs(x-u) <= 11+y*.03 and abs(y-v) <= 3+y*.005
                           for u, v, *_ in lamps):
            continue
        if not any(abs(x-u) < 9 and abs(y-v) < 17 for u, v in points):
            points.append((x, y))
    return [y / 2.5 for _, y in points]


def bike_status(img, cid, direction, bikes, cars, night):
    """Use separate sources as corroboration, never sum overlapping detections."""
    import numpy as np
    positions = [box[3] for box in bikes]
    if cid == "2702":
        if direction == "towards_jb":
            positions = [v for x, y, u, v in bikes if (x+u)/2 >= 475 and v >= 165]
        if night:
            lights = bke_lamps(img, direction, cars)
            if len(lights) > len(positions):
                positions = lights
        gray, mask, _, _ = lane_pixels(img, cid, direction, night)
        if direction == "towards_jb":
            from PIL import Image, ImageDraw
            deck = Image.new("L", (768, 432))
            ImageDraw.Draw(deck).polygon(BKE_BIKE_STRIP, fill=1)
            mask = np.asarray(deck) > 0
        road = gray[mask]
        if road.std() < 10 or (road < 30).mean() > .65 or (road > 235).mean() > .25:
            return "Uncertain"
    elif night and cid == "4703" and direction == "towards_jb":
        # bridge_night combines rider crops with tail lamps and suppresses duplicates.
        if len(positions) < 5:
            return "Uncertain"
    elif night or len(positions) < 2:
        # Mixed lanes and distant riders cannot be resolved reliably here.
        return "Uncertain"
    lo, hi = (165, 390) if cid == "2702" and direction == "towards_jb" else (0, 432)
    bands = np.histogram(positions, np.linspace(lo, hi, 9))[0]
    if len(positions) >= 18 and (bands >= 2).sum() >= 5:
        return "Heavy"
    if len(positions) >= 5 and (bands > 0).sum() >= 3:
        return "Moderate"
    return "Smooth"


def bridge_night(img, detections, riders):
    """Merge distinct vehicles at native resolution. Light geometry uses half-size pixels."""
    import numpy as np

    jb, sg = DIRECTIONS
    red, green, blue = np.asarray(img.resize((960, 540)), dtype=int).transpose(2, 0, 1)
    yy, xx = np.indices(green.shape)
    heads = lamp_clusters((red > 221) & (green > 223) & (blue > 226) &
                          (yy < .34*xx-30) & (yy > .27*xx-90) & (xx > 110))
    tails = lamp_clusters((red > 180) & (red-np.maximum(green, blue) > 47) &
                          (yy > .34*xx-24) & (yy < .40*xx+32) & (yy > 19))
    kept = []

    def add(direction, box, score, cls):
        x, y, u, v = np.asarray(box) / 2
        for label, previous, _, _ in kept:
            if direction != label:
                continue
            l, t, r, b = np.asarray(previous) / 2
            overlap = max(0, min(u, r)-max(x, l)) * max(0, min(v, b)-max(y, t))
            if overlap > .47 * min((u-x)*(v-y), (r-l)*(b-t)):
                return
            if abs((x+u-l-r)/2) < max(9, .45*(r-l)) and abs((y+v-t-b)/2) < max(22, .92*(b-t)):
                return
        kept.append((direction, box, score, cls))

    for direction, box, score, cls in detections:
        x, y, u, v = box
        center = (x+u)/4
        if cls != 3 and score < .40:
            continue
        if direction == jb and y < 600 and ((cls == 2 and score < .5) or v/2 < .345*center-3):
            continue
        if cls == 3 and ((score < .25 and v/2 < .35*center) or v-y < .8*(u-x)):
            continue
        add(direction, box, score, cls)

    # Horizontal pairs, with perspective-dependent spacing. Ignore vertical rain streaks.
    lamps = sorted((x, y) for x, y, n, w, h in heads if n >= 10 and h <= max(w*1.6, 7))
    for x, y in lamps:
        for u, v in lamps:
            gap = u-x
            if abs(y-v) > 3 or not .024*x < gap < .072*x:
                continue
            if any(d == sg and b[0]/2-6 <= x <= b[2]/2+6 and b[1]/2-5 <= y <= b[3]/2+10
                   for d, b, _, _ in kept):
                continue
            add(sg, [2*(x-gap*.7), max(0, 2*(y-gap*1.3)), 2*(u+gap*.5), 2*(y+gap*.45)], 0, 2)
            break

    for box, score, cls in riders:
        if score < .23:
            break
        x, y, u, v = np.asarray(box)/2
        center = (x+u)/2
        if v < .35*center and score < .4:
            continue
        if not (.34*center-9 < v < .41*center+38 or (v > 380 and center < 630) or (center > 650 and v > 280)):
            continue
        if cls == 0:
            if u-x < 6 or v-y < 12 or (v-y)/(u-x) > 3.2:
                continue
            if any(d == jb and c == 2 and b[0]/2-5 <= center <= b[2]/2+5 and b[3]/2 < y+8 < b[3]/2+35
                   for d, b, _, c in kept):
                continue
            lamp = any(x-3 <= px <= u+3 and y <= py <= v+9 and h <= 12 for px, py, _, _, h in tails)
            if not lamp and not any(c == 3 and abs((b[0]+b[2])/4-center) < 12 and abs(b[3]/2-v) < 23
                                    for b, _, c in riders):
                continue
        add(jb, box, score, 3)

    for px, py, size, w, h in tails:
        if not (95 < px < 320 and size >= 10 and h <= 14 and w <= 8):
            continue
        if any(d == jb and b[0]/2-10 <= px <= b[2]/2+10 and abs(b[3]/2-py) < 33 for d, b, _, _ in kept):
            continue
        if any(s > .17 and abs((b[0]+b[2])/4-px) < 10 and abs(b[3]/2-py) < 18 for b, s, _ in riders):
            add(jb, [2*(px-6), 2*(py-16), 2*(px+6), 2*(py+4)], 0, 3)
    return kept



def traffic_level(count: int, low_max: int = 35, medium_max: int = 75) -> str:
    if count <= low_max:
        return "Low"
    if count <= medium_max:
        return "Medium"
    return "Heavy"


def busiest_level(*levels: str) -> str:
    order = {"Low": 0, "Medium": 1, "Heavy": 2}
    valid = [lv for lv in levels if lv in order]
    return max(valid, key=lambda lv: order[lv]) if valid else "Unavailable"


def _is_4703_headlight_towards_sg(arr, box) -> bool:
    """Auto-detect night-time SG-bound vehicles inside 4703's middle lane by white headlights vs red taillights."""
    import numpy as np

    H, W = arr.shape[:2]
    x1, y1 = max(0, int(box[0])), max(0, int(box[1]))
    x2, y2 = min(W, int(box[2])), min(H, int(box[3]))
    crop = arr[y1:y2, x1:x2]
    if crop.size == 0:
        return False
    R, G, B = crop[..., 0], crop[..., 1], crop[..., 2]
    gray = 0.299 * R + 0.587 * G + 0.114 * B
    white_hl = int(((gray >= 215.0) & (np.abs(R - B) < 38.0)).sum())
    red_tl = int(((R >= 145.0) & ((R - G) >= 35.0) & ((R - B) >= 35.0)).sum())
    return white_hl >= 12 and white_hl >= red_tl * 1.5


# Eight equal sections along the existing road masks. These are initial
# geometry heuristics, not measurements of speed or immigration wait times.
# Minimum independent detections, adjacent occupied sections (medium/heavy).
QUEUE_LIMITS = {
    "2701": (8, 16, 3, 5),   # diagonal bridge
    "2702": (6, 12, 3, 5),   # shorter split approach
    "4703": (8, 16, 3, 5),   # Second Link
    "4713": (6, 12, 3, 5),   # outbound ramp
}


def queue_profile(img, cid, direction, night, boxes):
    import numpy as np
    from PIL import Image, ImageDraw

    gray, mask, axis, bins = lane_pixels(img, cid, direction, night)
    paint = Image.new("L", (768, 432))
    draw = ImageDraw.Draw(paint)
    centers = []
    for box in boxes:
        x, y, u, v = (float(value) / 2.5 for value in box)
        cx, cy = int((x + u) / 2), int(y + .8 * (v - y))
        if 0 <= cx < 768 and 0 <= cy < 432 and mask[cy, cx]:
            draw.rectangle((x, y, u, v), fill=1)
            centers.append(axis[cy, cx])
    covered = mask & (np.asarray(paint) > 0)
    area = np.histogram(axis[mask], bins)[0]
    occupancy = np.histogram(axis[covered], bins)[0] / np.maximum(1, area)
    hits = np.histogram(centers, bins)[0]
    # A truck spanning several sections must not look like a line of cars.
    run = longest = run_25 = longest_25 = 0
    for occ, hit in zip(occupancy, hits):
        dense = occ >= .30 and hit > 0
        dense_25 = occ >= .25 and hit > 0
        run = run + 1 if dense else 0
        run_25 = run_25 + 1 if dense_25 else 0
        longest = max(longest, run)
        longest_25 = max(longest_25, run_25)
    medium, heavy, short, long = QUEUE_LIMITS[cid]
    level = "Low"
    if len(centers) >= heavy and longest >= long:
        level = "Heavy"
    elif cid == "2702" and direction == "towards_jb" and len(centers) >= 40 and (longest >= short or longest_25 >= short):
        # 2702's towards_jb mask spans the separate motorcycle viaduct (excluded from car boxes),
        # so 40+ cars filling 3+ contiguous ramp sections (>=0.25) is already a heavy Causeway approach jam.
        level = "Heavy"
    elif len(centers) >= medium and longest >= short:
        level = "Medium"
    elif cid == "2702" and direction == "towards_jb" and len(centers) >= 24:
        # Prevent a packed BKE/Causeway car ramp from collapsing to Low on a slight bin-edge dip.
        level = "Medium"
    # A washed-out view with little detector support cannot establish light traffic.
    if night and level == "Low" and (gray[mask] > 240).mean() > .15:
        level = "Unavailable"
    return dict(level=level, adjacent_sections=longest, occupancy=[round(float(x), 3) for x in occupancy])


def compare_scans(current, previous):
    """Report changes in occupied road area only, never infer vehicle speed."""
    for row in current["cameras"]:
        old = next((r for r in previous.get("cameras", []) if r["camera_id"] == row["camera_id"]), None)
        if not old or not old.get("density") or not row.get("density"):
            continue
        try:
            gap = (frame_time(row["timestamp"]) - frame_time(old["timestamp"])).total_seconds()
        except (TypeError, ValueError, KeyError):
            continue
        if not 0 < gap <= 1200 or is_night(row["timestamp"]) != is_night(old["timestamp"]):
            continue
        for key, profile in row["density"].items():
            before = old["density"].get(key, {})
            if before.get("level") not in ("Low", "Medium", "Heavy") or profile["level"] == "Unavailable":
                continue
            if len(before.get("occupancy", [])) == 8:
                profile["change_pp"] = round(100 * (sum(profile["occupancy"]) - sum(before["occupancy"])) / 8, 1)
                profile["interval_seconds"] = round(gap)


def normalize_camera_frame(img, *, lta=False):
    """Map equivalent wide frames onto the detector's 1920x1080 lane masks."""
    from PIL import Image
    width, height = img.size
    # OneMotoring also serves CIF thumbnails. Only use these as per-camera
    # previews. They cannot establish lane density for a route comparison.
    if lta and img.size == (352, 288):
        return img.convert("RGB").resize((1920, 1080), Image.Resampling.BILINEAR)
    if not (320 <= width <= 4096 and 175 <= height <= 2304 and abs((width / height) / (16 / 9) - 1) <= .04):
        return None
    rgb = img.convert("RGB")
    return rgb if rgb.size == (1920, 1080) else rgb.resize((1920, 1080), Image.Resampling.BILINEAR)


def analyze_camera(sess, cam, save_samples_dir):
    cid, stamp = cam["camera_id"], cam.get("timestamp")
    lanes = LANES[cid]["lanes"]

    def unavailable(reason):
        return camera_result(cid, stamp, {d: "Unavailable" for d in lanes}, [], reason)

    if not fresh(stamp):
        return unavailable("stale")
    url = cam.get("image", "")
    if not isinstance(url, str) or not re.fullmatch(r"https://(?:datamall\.lta\.gov\.sg|images\.data\.gov\.sg)/[\w./-]+\.jpg", url):
        return unavailable("invalid")
    from PIL import Image
    try:
        response = requests.get(url, timeout=15, allow_redirects=False)
        response.raise_for_status()
        img = Image.open(io.BytesIO(response.content))
        print(f"Camera {cid} input {img.width}x{img.height} at {stamp}")
        source_size = img.size
        img = normalize_camera_frame(img, lta=url.startswith("https://datamall.lta.gov.sg/"))
        if img is None:
            return unavailable("framing")
    except (requests.RequestException, OSError, Image.DecompressionBombError):
        return unavailable("image")
    if save_samples_dir:
        save_samples_dir.mkdir(parents=True, exist_ok=True)
        img.save(save_samples_dir / f"cam_{cid}_{frame_time(stamp):%Y%m%d_%H%M%S}.jpg", quality=92)
    night = is_night(stamp)

    # Always run vehicle detection and keep rough estimates (never wipe out frames for glare/contraflow).
    import numpy as np

    img_arr = np.asarray(img, dtype=np.float32) if (night and cid == "4703") else None
    found = []
    boxes, scores, classes = detect_vehicles(sess, img, camera_id=cid)
    for box, score, cls in zip(boxes, scores, classes):
        x, y, u, v = [float(z) / 2.5 for z in box]
        d = classify_direction(cid, (x + u) / 2, y + .8 * (v - y), 768, 432)
        if d not in lanes:
            continue
        if cid == "2701" and x < 160 and y > 365 and u - x > 38:
            continue
        if cid == "2702" and d == "towards_sg" and u - x > 75:
            continue
        if cid == "4703" and cls == 2 and u - x < 9:
            continue
        if (
            img_arr is not None
            and d == "towards_jb"
            and point_in_polygon((box[0] + box[2]) / 2.0, box[1] + 0.8 * (box[3] - box[1]), TUAS_4703_CONTRAFLOW_WEDGE)
            and _is_4703_headlight_towards_sg(img_arr, box)
        ):
            d = "towards_sg"
        found.append((d, box, float(score), int(cls)))

    if source_size == (352, 288):
        return dict(unavailable("preview"), source_size=list(source_size), detected_vehicles=len(found))

    if night and cid == "4703" and detect_onnx_format(sess) == "yolox":
        found = bridge_night(img, found, rider_crops(sess, img))

    counts = {label: 0 for label in VEHICLE_CLASSES.values()}
    for _, _, _, cls in found:
        counts[VEHICLE_CLASSES[cls]] += 1

    dir_counts = {d: sum(1 for fd, _, _, _ in found if fd == d) for d in lanes}
    extra_est = 0
    extra_4713_bikes = 0
    if cid == "2702" and "towards_jb" in dir_counts:
        viaduct_poly = [(px / 2.5, py / 2.5) for px, py in WOODLANDS_2702_BIKE_VIADUCT]
        existing_viaduct = sum(
            1 for fd, box, _, _ in found
            if fd == "towards_jb"
            and point_in_polygon((box[0] + box[2]) / 5.0, (box[1] + box[3]) / 5.0, viaduct_poly)
        )
        viaduct_est = min(180, estimate_2702_bike_viaduct_count(img))
        extra_viaduct_bikes = max(0, viaduct_est - existing_viaduct)
        if extra_viaduct_bikes > 0:
            counts["motorcycle"] += extra_viaduct_bikes
            dir_counts["towards_jb"] += extra_viaduct_bikes
            extra_est += extra_viaduct_bikes
    elif cid == "4713" and "towards_jb" in dir_counts:
        bike_poly = [(px / 2.5, py / 2.5) for px, py in TUAS_4713_BIKE_LANE]
        existing_bike_lane = sum(
            1 for fd, box, _, cls in found
            if fd == "towards_jb"
            and cls == 3
            and point_in_polygon((box[0] + box[2]) / 5.0, (box[1] + box[3]) / 5.0, bike_poly)
        )
        bike_lane_est = min(180, estimate_4713_bike_lane_count(img))
        extra_4713_bikes = max(0, bike_lane_est - existing_bike_lane)
        if extra_4713_bikes > 0:
            counts["motorcycle"] += extra_4713_bikes
            dir_counts["towards_jb"] += extra_4713_bikes
            extra_est += extra_4713_bikes
    # Keep projected bikes separate from the car-lane density calculation,
    # and apply contrast-verified night headlight-bloom recovery on 2701/4713.
    density = {d: queue_profile(img, cid, d, night,
                 [box for fd, box, _, cls in found if fd == d and cls != 3]) for d in lanes}
    if night and cid == "2702" and "towards_jb" in density and has_2702_night_jb_jam(img):
        density["towards_jb"]["level"] = "Heavy"
    if night and cid == "2701" and "towards_sg" in dir_counts:
        far_poly = [(px / 2.5, py / 2.5) for px, py in WOODLANDS_2701_FAR_SG]
        existing_far = sum(
            1 for fd, box, _, _ in found
            if fd == "towards_sg"
            and point_in_polygon((box[0] + box[2]) / 5.0, (box[1] + box[3]) / 5.0, far_poly)
        )
        far_est = estimate_2701_far_sg_queue(img)
        extra_far = max(0, far_est - existing_far)
        if extra_far > 0:
            counts["car"] += extra_far
            dir_counts["towards_sg"] += extra_far
            extra_est += extra_far
    elif night and cid == "4713" and "towards_jb" in dir_counts:
        viaduct_est = estimate_4713_night_queue(img)
        car_jb_count = dir_counts["towards_jb"] - extra_4713_bikes
        extra_jb = max(0, viaduct_est - car_jb_count)
        if extra_jb > 0:
            counts["car"] += extra_jb
            dir_counts["towards_jb"] += extra_jb
            extra_est += extra_jb
            if viaduct_est >= 60:
                density["towards_jb"]["level"] = "Heavy"
            elif viaduct_est >= 35 and density["towards_jb"]["level"] in ("Low", "Unavailable"):
                density["towards_jb"]["level"] = "Medium"
    statuses = {d: density[d]["level"] for d in lanes}
    if "Unavailable" in statuses.values():
        return unavailable("glare")
    result = dict(
        camera_id=cid,
        label=LABELS[cid],
        timestamp=stamp,
        count_quality="available",
        source_size=list(source_size),
        detected_vehicles=len(found),
        total_vehicles=len(found) + extra_est,
        density=density,
        counts=counts,
    )
    for d in lanes:
        result[d] = dir_counts[d]
        result[d + "_status"] = statuses[d]
    return result


def analyze_checkpoint_group(sess, cameras, save_samples_dir=None):
    rows = [analyze_camera(sess, cam, save_samples_dir) for cam in cameras if cam.get("camera_id") in LANES]
    ok_rows = [c for c in rows if isinstance(c.get("counts"), dict)]

    def direction_level(direction):
        relevant = [c for c in ok_rows if direction in LANES[c["camera_id"]]["lanes"]]
        if not relevant or any(type(c.get(direction)) is not int or c[direction] < 0
                               or c.get(direction + "_status") not in ("Low", "Medium", "Heavy")
                               for c in relevant):
            return "Unavailable"
        return busiest_level(*(c[direction + "_status"] for c in relevant))

    jb_status = direction_level("towards_jb")
    sg_status = direction_level("towards_sg")
    # 4713 only sees outbound traffic. If 4703 is missing, retain 4713's
    # own reading without manufacturing a zero inbound count or a route total.
    if "Unavailable" in (jb_status, sg_status) or any(c.get("count_quality") == "preview" for c in rows):
        return dict(
            cameras=rows, schema=2, status="Unavailable", total_vehicles=None,
            weighted_load=None, counts=None, towards_jb=None, towards_sg=None,
            towards_jb_status="Unavailable", towards_sg_status="Unavailable",
            towards_jb_count_reason=None,
        )
    counts = {name: sum(int(c["counts"].get(name) or 0) for c in ok_rows) for name in VEHICLE_CLASSES.values()}
    towards_jb = sum(int(c.get("towards_jb") or 0) for c in ok_rows if isinstance(c.get("towards_jb"), int))
    towards_sg = sum(int(c.get("towards_sg") or 0) for c in ok_rows if isinstance(c.get("towards_sg"), int))
    total = sum(counts.values())
    weighted = counts["car"] + .5 * counts["motorcycle"] + 2 * (counts["truck"] + counts["bus"])
    return dict(
        cameras=rows,
        schema=2,
        total_vehicles=total,
        weighted_load=weighted,
        counts=counts,
        towards_jb_count_reason=None,
        towards_jb=towards_jb,
        towards_jb_status=jb_status,
        towards_sg=towards_sg,
        towards_sg_status=sg_status,
        status=busiest_level(jb_status, sg_status),
    )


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
    # Keep a quarter-hour history even when inference runs more frequently.
    if snapshots:
        try:
            prior = frame_time(snapshots[-1]["timestamp_sgt"])
            if int(prior.timestamp() // 900) == int(now_sgt.timestamp() // 900):
                snapshots.pop()
        except (KeyError, ValueError, TypeError):
            pass
    snapshots.append(snap)
    snapshots = snapshots[-MAX_HISTORY_ENTRIES:]

    history = {
        "model": "D-FINE-L ONNX (Apache-2.0, road-zone tiled detection)",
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
    if not any(cid in by_id for cid in wanted):
        return []
    return [by_id.get(cid, {"camera_id": cid}) for cid in wanted]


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
    options = ort.SessionOptions()
    options.intra_op_num_threads = min(4, os.cpu_count() or 1)
    sess = ort.InferenceSession(str(model_path), options, providers=["CPUExecutionProvider"])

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
        else "D-FINE-L ONNX (Apache-2.0, road-zone tiled detection)"
    )
    traffic = {
        "schema": 2,
        "model": model_label,
        "source_name": checkpoints.get("source_name", "LTA / data.gov.sg"),
        "last_updated": now_utc.isoformat(),
        "note": "AI counts visible vehicles on public LTA approach cameras. Actual immigration counter queues inside the complex may differ.",
        "woodlands": woodlands,
        "tuas": tuas,
    }
    try:
        previous = json.loads(TRAFFIC_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}
    if previous.get("model") == model_label:
        for key in DASHBOARD_CAMERA_IDS:
            compare_scans(traffic[key], previous.get(key) or {})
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
