import importlib.util
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]


def load_analyze():
    path = ROOT / "scripts" / "analyze-checkpoints.py"
    spec = importlib.util.spec_from_file_location("analyze_checkpoints", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class CheckpointAccuracyGuardsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_analyze()
        cls.src = (ROOT / "scripts" / "analyze-checkpoints.py").read_text(encoding="utf-8")

    def test_dfine_l_model_locked(self):
        self.assertEqual(self.mod.MODEL_PATH.name, "dfine_l.onnx")
        self.assertIn("dfine_l_coco-ONNX", self.mod.MODEL_URL)
        wf = (ROOT / ".github" / "workflows" / "checkpoint-traffic.yml").read_text(encoding="utf-8")
        self.assertIn("dfine-l-onnx-v1", wf)

    def test_all_four_camera_guards_remain_wired(self):
        for symbol in (
            "estimate_2702_bike_viaduct_count",
            "has_2702_night_jb_jam",
            "estimate_2701_far_sg_queue",
            "estimate_4713_bike_lane_count",
            "estimate_4713_night_queue",
            "_is_4703_headlight_towards_sg",
        ):
            self.assertTrue(callable(getattr(self.mod, symbol, None)), f"Missing {symbol}")
            # Must be defined AND called inside analyze_camera (at least 2 occurrences).
            self.assertGreaterEqual(self.src.count(symbol), 2, f"{symbol} appears unwired")

    def test_2701_far_sg_night_bloom_guard(self):
        dark = Image.new("RGB", (1920, 1080), (45, 45, 50))
        self.assertEqual(self.mod.estimate_2701_far_sg_queue(dark), 0)

        sim = dark.copy()
        ImageDraw.Draw(sim).polygon(self.mod.WOODLANDS_2701_FAR_SG, fill=(145, 145, 150))
        dr = ImageDraw.Draw(sim)
        for i in range(0, 260, 12):
            dr.rectangle([1560 + i, 470 - i // 2, 1600 + i, 520 - i // 2], fill=(245, 245, 245))
        self.assertGreater(self.mod.estimate_2701_far_sg_queue(sim), 0)

    def test_4713_night_bloom_guard(self):
        dark = Image.new("RGB", (1920, 1080), (45, 45, 50))
        white = Image.new("RGB", (1920, 1080), (255, 255, 255))
        self.assertEqual(self.mod.estimate_4713_night_queue(dark), 0)
        self.assertEqual(self.mod.estimate_4713_night_queue(white), 0)

        sim = dark.copy()
        ImageDraw.Draw(sim).polygon(self.mod.TUAS_4713_VIADUCT_DECK, fill=(160, 160, 165))
        ImageDraw.Draw(sim).polygon(self.mod.TUAS_4713_VIADUCT_DECK[:3] + [(1600, 420)], fill=(235, 235, 240))
        self.assertGreaterEqual(self.mod.estimate_4713_night_queue(sim), 60)

    def test_4713_bike_lane_guard(self):
        for color in ((45, 45, 50), (120, 120, 120), (230, 230, 230)):
            blank = Image.new("RGB", (1920, 1080), color)
            self.assertEqual(self.mod.estimate_4713_bike_lane_count(blank), 0)

        sim = Image.new("RGB", (1920, 1080), (110, 110, 115))
        dr = ImageDraw.Draw(sim)
        for y in range(320, 620, 8):
            for x in range(1430, 1850, 8):
                val = 235 if ((x + y) // 8) % 2 == 0 else 45
                dr.rectangle([x, y, x + 5, y + 5], fill=(val, val, val))
        self.assertGreater(self.mod.estimate_4713_bike_lane_count(sim), 0)

    def test_4703_headlight_vs_taillight_direction(self):
        hl = np.full((60, 80, 3), 80, dtype=np.float32)
        hl[20:30, 20:35] = (240, 240, 240)
        self.assertTrue(self.mod._is_4703_headlight_towards_sg(hl, (0, 0, 80, 60)))

        tl = np.full((60, 80, 3), 80, dtype=np.float32)
        tl[20:30, 20:35] = (220, 40, 35)
        self.assertFalse(self.mod._is_4703_headlight_towards_sg(tl, (0, 0, 80, 60)))

    def test_2702_packed_car_ramp_rates_heavy(self):
        img = Image.new("RGB", (1920, 1080), (110, 110, 115))
        _, mask, axis, bins = self.mod.lane_pixels(img, "2702", "towards_jb", False)
        # Fill 3 contiguous ramp sections with 45 car-sized boxes (15 per section).
        boxes = []
        for left, right in list(zip(bins, bins[1:]))[-3:]:
            ys, xs = np.where(mask & (axis >= left) & (axis < right))
            self.assertGreater(len(xs), 0)
            for idx in np.linspace(0, len(xs) - 1, 15, dtype=int):
                u, v = xs[idx] * 2.5, ys[idx] * 2.5
                boxes.append((u - 70, v - 110, u + 70, v + 30))
        profile = self.mod.queue_profile(img, "2702", "towards_jb", False, boxes)
        self.assertGreaterEqual(profile["adjacent_sections"], 3)
        self.assertEqual(profile["level"], "Heavy")

    def test_2702_car_lane_mask_excludes_full_bike_viaduct(self):
        img = Image.new("RGB", (1920, 1080), (110, 110, 115))
        _, mask, _, _ = self.mod.lane_pixels(img, "2702", "towards_jb", False)
        # Midpoint inside WOODLANDS_2702_BIKE_VIADUCT (scaled 1920x1080 -> 768x432)
        self.assertFalse(bool(mask[260, 600]))
        self.assertFalse(bool(mask[320, 680]))

    def test_2702_night_jb_jam_guard(self):
        for color in ((45, 45, 50), (120, 120, 120), (245, 245, 245)):
            blank = Image.new("RGB", (1920, 1080), color)
            self.assertFalse(self.mod.has_2702_night_jb_jam(blank))

        sim = Image.new("RGB", (1920, 1080), (95, 95, 100))
        dr = ImageDraw.Draw(sim)
        dr.polygon(self.mod.WOODLANDS_2702_UPPER_CURVE, fill=(225, 225, 230))
        self.assertTrue(self.mod.has_2702_night_jb_jam(sim))

        washed = sim.copy()
        ImageDraw.Draw(washed).polygon(self.mod.WOODLANDS_2702_WALL_REF, fill=(225, 225, 230))
        self.assertFalse(self.mod.has_2702_night_jb_jam(washed))


if __name__ == "__main__":
    unittest.main()
