import importlib.util
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
CAM_TS = "2026-12-13T19:56:30+08:00"
GENERATED = "2026-12-13T12:01:13+00:00"


def load(name):
    path = ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def group(camera, when=CAM_TS):
    return {
        "status": "Heavy", "total_vehicles": 181, "towards_jb": 180, "towards_sg": 1,
        "towards_jb_status": "Heavy", "towards_sg_status": "Smooth",
        "counts": {"car": 180, "bus": 1}, "cameras": [{"camera_id": camera, "timestamp": when}],
    }


class CheckpointGlareTests(unittest.TestCase):
    def test_glare_is_unknown_not_zero_and_keeps_singapore_direction(self):
        mod = load("analyze-checkpoints.py")
        clear = Image.new("RGB", (1920, 1080), (60, 60, 60))
        floodlit = clear.copy()
        ImageDraw.Draw(floodlit).polygon(mod.TUAS_4713_VIADUCT_DECK, fill=(215, 215, 215))
        self.assertFalse(mod.has_4713_viaduct_glare(floodlit, night=True))
        glare = clear.copy()
        ImageDraw.Draw(glare).polygon(mod.TUAS_4713_VIADUCT_DECK, fill=(240, 240, 240))
        self.assertTrue(mod.has_4713_viaduct_glare(glare))

        def jpg(img):
            fp = io.BytesIO()
            img.save(fp, format="JPEG")
            return SimpleNamespace(content=fp.getvalue(), raise_for_status=lambda: None)

        cameras = [{"camera_id": cid, "image": f"https://images.data.gov.sg/{cid}.jpg", "timestamp": CAM_TS} for cid in ("4703", "4713")]
        with (
            patch.object(mod, "detect_onnx_format", return_value="yolo11"),
            patch.object(mod, "fresh", return_value=True),
            patch.object(mod, "lane_status", return_value="Smooth"),
            patch.object(mod, "detect_4703_contraflow", return_value=False),
            patch.object(mod.requests, "get", side_effect=lambda url, **_: jpg(glare if "4713" in url else clear)),
            patch.object(mod, "detect_vehicles", return_value=([[1200, 200, 1260, 250]], [0.99], [2])),
        ):
            result = mod.analyze_checkpoint_group(None, cameras)
        self.assertEqual(result["cameras"][1]["towards_jb_status"], "Uncertain")
        self.assertEqual(result["towards_jb_count_reason"], "glare")
        self.assertIsNone(result["towards_jb"])
        self.assertIsNone(result["total_vehicles"])
        self.assertIsNone(result["counts"])
        self.assertEqual(result["towards_sg"], 1)
        self.assertEqual(result["cameras"][1]["count_quality"], "glare")
        self.assertEqual(result["cameras"][1]["timestamp"], CAM_TS)

        valid = {"status": "Smooth", "total_vehicles": 4, "weighted_load": 4, "towards_jb": 3, "towards_sg": 1}
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(mod, "HISTORY_FILE", Path(temp) / "history.json"):
                history = mod.update_history({"last_updated": GENERATED, "tuas": result, "woodlands": valid})
        self.assertIsNone(history["snapshots"][0]["tuas_to_jb"])
        self.assertIsNone(history["by_day_hour"][0]["tuas_avg_load"])
        self.assertEqual(history["by_day_hour"][0]["woodlands_avg_load"], 4)

    def test_woodlands_inbound_reports_detections_not_full_queue(self):
        mod = load("render-static-pages.py")
        wood = group("2701")
        wood.update(towards_sg=42, towards_sg_status="Heavy", total_vehicles=303)
        traffic = {"last_updated": GENERATED, "woodlands": wood, "tuas": group("4713")}
        for rendered in (
            mod.render_checkpoint_ai(traffic, "woodlands"),
            mod.render_travel_advisor(traffic),
            mod.render_travel_briefing({}, traffic, {}),
        ):
            self.assertIn("Heavy (Long queue · ~40+)", rendered)
            self.assertNotIn("~300+", rendered)
            self.assertNotIn("303 visible vehicles", rendered)
        self.assertNotIn("Est. mix", mod.render_checkpoint_ai(traffic, "woodlands"))
        wood.update(towards_sg=0, towards_sg_status="Smooth")
        self.assertEqual(mod.woodlands_inbound_text(wood), "Smooth (Clear · 0)")
        wood["towards_sg"] = None
        self.assertEqual(mod.woodlands_inbound_text(wood), "Reading unavailable")

    def test_tuas_camera_only_glare_estimate(self):
        mod = load("render-static-pages.py")
        tuas = group("4713")
        tuas["towards_jb_count_reason"] = "glare"
        tuas["towards_jb"] = None
        alternate = {"camera_id": "4703", "count_quality": "available", "towards_jb": 33,
                     "timestamp": CAM_TS}
        tuas["cameras"].append(alternate)
        traffic = {"last_updated": GENERATED, "woodlands": group("2701"), "tuas": tuas}
        self.assertIn("Cam 4703 only: Building up · ~30+ towards JB", mod.render_checkpoint_ai(traffic, "tuas"))
        self.assertNotIn("is-recommended", mod.render_travel_advisor(traffic))
        self.assertIsNone(tuas["towards_jb"])
        alternate["timestamp"] = "2026-12-13T19:57:30+08:00"
        self.assertEqual(mod.outbound_count_notice(tuas, "tuas"), "Count unavailable due to glare")
        alternate["timestamp"] = CAM_TS
        alternate["count_quality"] = "glare"
        self.assertEqual(mod.outbound_count_notice(tuas, "tuas"), "Count unavailable due to glare")

    def test_static_renderers_preserve_clear_counts_and_hide_glare(self):
        mod = load("render-static-pages.py")
        wood = group("2701")
        tuas = group("4713")
        traffic = {"last_updated": GENERATED, "woodlands": wood, "tuas": tuas}
        self.assertEqual(mod.outbound_count_notice(tuas, "tuas"), "Nighttime count not verified")
        tuas["towards_jb_count_reason"] = "glare"
        # An old count must be hidden even if an inconsistent payload still carries it.
        panel = mod.render_checkpoint_ai(traffic, "tuas")
        self.assertIn("Count unavailable due to glare", panel)
        self.assertNotIn("~180+", panel)
        self.assertNotIn("Est. mix", panel)
        self.assertIn("7:56 pm", panel)
        self.assertNotIn("8:01 pm", panel)
        advisor = mod.render_travel_advisor(traffic)
        self.assertIn("No crossing recommendation", advisor)
        self.assertNotIn("is-recommended", advisor)
        self.assertIn("Towards SG: Smooth", advisor)
        self.assertIn("Count unavailable due to glare", mod.render_travel_briefing(
            {"tuas": [{"timestamp": "2026-12-13T20:06:10+08:00"}]}, traffic, {}))
        self.assertIn("Count unavailable due to glare", mod.render_home_snapshot(traffic, {}, {}, {}, {}, {}))
        self.assertIn("Count unavailable due to glare", mod.render_visit_live({}, {}, {}, traffic))
        tuas.pop("towards_jb_count_reason")
        tuas["cameras"][0]["count_quality"] = "available"
        tuas["towards_jb"] = 4
        saved_advisor = mod.render_travel_advisor(traffic)
        self.assertIn("Last recorded status", saved_advisor)
        self.assertIn("until camera times are checked", saved_advisor)
        self.assertIn("7:56 pm", saved_advisor)
        self.assertNotIn("approach now", saved_advisor)
        self.assertNotIn("is-recommended", saved_advisor)
        self.assertNotIn("Est. mix", mod.render_checkpoint_ai(traffic, "tuas"))
        legacy_day = group("4713", "2026-12-13T13:56:17+08:00")
        self.assertEqual(mod.outbound_count_notice(legacy_day, "tuas"), "")

    @unittest.skipUnless(shutil.which("node"), "Node is required for the live-renderer test")
    def test_live_browser_logic_with_unverified_and_glare_data(self):
        subprocess.run(["node", str(ROOT / "tests" / "test-checkpoint-glare.cjs")],
                       check=True, cwd=ROOT, timeout=20)


if __name__ == "__main__":
    unittest.main()
