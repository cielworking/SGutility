import importlib.util
import io
import subprocess
import shutil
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


class CheckpointGlareTests(unittest.TestCase):
    def test_analyze_camera_keeps_rough_counts_without_glare_or_contraflow_wipeout(self):
        mod = load("analyze-checkpoints.py")
        glare = Image.new("RGB", (1920, 1080), (60, 60, 60))
        ImageDraw.Draw(glare).polygon(mod.TUAS_4713_VIADUCT_DECK, fill=(240, 240, 240))

        def jpg(img):
            fp = io.BytesIO()
            img.save(fp, format="JPEG")
            return SimpleNamespace(content=fp.getvalue(), raise_for_status=lambda: None)

        cameras = [
            {"camera_id": "4703", "image": "https://images.data.gov.sg/4703.jpg", "timestamp": CAM_TS},
            {"camera_id": "4713", "image": "https://images.data.gov.sg/4713.jpg", "timestamp": CAM_TS},
        ]
        with (
            patch.object(mod, "detect_onnx_format", return_value="yolo11"),
            patch.object(mod, "fresh", return_value=True),
            patch.object(mod.requests, "get", return_value=jpg(glare)),
            patch.object(mod, "detect_vehicles", return_value=([[1200, 200, 1260, 250]], [0.99], [2])),
        ):
            result = mod.analyze_checkpoint_group(None, cameras)
        self.assertEqual(result["cameras"][0]["count_quality"], "available")
        self.assertEqual(result["cameras"][1]["count_quality"], "available")
        self.assertIn(result["status"], ("Low", "Medium", "Heavy"))
        self.assertIsNotNone(result["total_vehicles"])
        self.assertIsNotNone(result["counts"])
        self.assertIsNone(result["towards_jb_count_reason"])

    def test_simple_summary_shows_totals_and_low_medium_heavy_only(self):
        mod = load("render-static-pages.py")
        wood = {
            "status": "Heavy", "total_vehicles": 77, "towards_jb": 66, "towards_sg": 11,
            "counts": {"car": 57, "motorcycle": 7, "bus": 10, "truck": 3},
            "cameras": [{"camera_id": "2701", "timestamp": CAM_TS}, {"camera_id": "2702", "timestamp": CAM_TS}],
        }
        tuas = {
            "status": "Medium", "total_vehicles": 52, "towards_jb": 52, "towards_sg": 0,
            "counts": {"car": 40, "motorcycle": 1, "bus": 6, "truck": 5},
            "cameras": [{"camera_id": "4703", "timestamp": CAM_TS}, {"camera_id": "4713", "timestamp": CAM_TS}],
        }
        # Both counts fall in the former Medium band. Density distinguishes them.
        for group, level in ((wood, "Medium"), (tuas, "Low")):
            for cam in group["cameras"]:
                cam["density"] = {"towards_jb": {"level": level}, "towards_sg": {"level": "Low"}}
        traffic = {"schema": 2, "last_updated": GENERATED, "woodlands": wood, "tuas": tuas}
        panel = mod.render_checkpoint_ai(traffic, "woodlands")
        self.assertIn("Medium", panel)
        self.assertIn("Towards JB", panel)
        self.assertIn("~60+", panel)
        self.assertIn("Towards SG", panel)
        self.assertIn("~10+", panel)
        self.assertIn("is-medium", panel)
        self.assertIn("is-low", panel)
        self.assertNotIn("Est. vehicles:", panel)
        self.assertNotIn("Est. bikes:", panel)
        for banned in ("Glare", "Contraflow", "Uncertain", "Limited view", "Queue likely"):
            self.assertNotIn(banned, panel)
        advisor = mod.render_travel_advisor(traffic)
        self.assertIn("Lower visible density to JB at Tuas", advisor)
        self.assertIn("is-recommended", advisor)
        home = mod.render_home_snapshot(traffic, {}, {}, {}, {}, {})
        self.assertIn('data-density="woodlands"', home)
        self.assertNotIn("Medium (~60+ JB)", home)
        self.assertIn('data-density="tuas"', home)
        self.assertNotIn("Medium (~50+ JB)", home)

    @unittest.skipUnless(shutil.which("node"), "Node is required for the live-renderer test")
    def test_live_browser_logic(self):
        subprocess.run(["node", str(ROOT / "tests" / "test-checkpoint-glare.cjs")],
                       check=True, cwd=ROOT, timeout=20)


if __name__ == "__main__":
    unittest.main()
