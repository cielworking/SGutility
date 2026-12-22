import importlib.util
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image
import numpy as np


def script(name):
    path = Path(__file__).resolve().parents[1] / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ai = script("analyze-checkpoints")
renderer = script("render-static-pages")


class DensityTests(unittest.TestCase):
    def test_sparse_and_dense_same_count(self):
        image = Image.new("RGB", (1920, 1080))
        for cid, config in ai.LANES.items():
            for direction in config["lanes"]:
                with self.subTest(camera=cid, direction=direction):
                    _, mask, axis, bins = ai.lane_pixels(image, cid, direction, True)
                    sparse, dense = [], []
                    for left, right in zip(bins, bins[1:]):
                        y, x = np.where(mask & (axis >= left) & (axis < right))
                        if not len(x):
                            continue
                        for index in [len(x)//3, 2*len(x)//3]:
                            u, v = x[index]*2.5, y[index]*2.5
                            sparse.append((u-1, v-2, u+1, v+.5))
                            dense.append((u-180, v-320, u+180, v+80))
                    self.assertEqual(ai.queue_profile(image,cid,direction,True,sparse)["level"],"Low")
                    self.assertEqual(ai.queue_profile(image,cid,direction,True,dense)["level"],"Heavy")

    def test_compatible_camera_dimensions(self):
        for size in ((320,180), (640,360), (1280,720), (1920,1069), (1920,1080)):
            self.assertEqual(ai.normalize_camera_frame(Image.new("RGB",size)).size,(1920,1080))
        for size in ((640,480), (120,80), (360,640)):
            self.assertIsNone(ai.normalize_camera_frame(Image.new("RGB",size)))

    def test_cif_only_for_lta(self):
        frame = Image.new("RGB", (352,288))
        self.assertIsNone(ai.normalize_camera_frame(frame))
        self.assertEqual(ai.normalize_camera_frame(frame,lta=True).size,(1920,1080))
        self.assertIsNone(ai.normalize_camera_frame(Image.new("RGB",(640,480)),lta=True))

    def test_cif_preview_suppresses_combined_rating(self):
        import io
        from unittest.mock import Mock, patch
        data = io.BytesIO()
        Image.new("RGB",(352,288)).save(data,format="JPEG")
        cam = dict(camera_id="2701",timestamp=datetime.now(timezone.utc).isoformat(),
                   image="https://datamall.lta.gov.sg/trafficsmart/images/test.jpg")
        with patch.object(ai.requests,"get",return_value=Mock(content=data.getvalue())), patch.object(
                ai,"detect_vehicles",return_value=([],[],[])):
            result = ai.analyze_checkpoint_group(None,[cam])
        self.assertEqual(result["cameras"][0]["count_quality"],"preview")
        self.assertEqual(result["cameras"][0]["detected_vehicles"],0)
        self.assertIsNone(result["total_vehicles"])
        self.assertEqual(result["status"],"Unavailable")

    def test_uniform_glare_is_not_a_queue(self):
        image = Image.new("RGB", (1920,1080), "white")
        for cid in ai.LANES:
            p = ai.queue_profile(image,cid,"towards_jb",True,[])
            self.assertEqual(p["level"],"Unavailable")

    def test_compare_scans(self):
        now = datetime.now(timezone.utc)
        def group(seconds, amount):
            return {"cameras":[{"camera_id":"2701","timestamp":(now-timedelta(seconds=seconds)).isoformat(),
                    "density":{"towards_sg":{"level":"Low","occupancy":[amount]*8}}}]}
        now = now.replace(hour=6,minute=30)
        new = group(0,.1)
        profile = new["cameras"][0]["density"]["towards_sg"]
        for lag in (0, 1300):
            ai.compare_scans(new,group(lag,.5))
            self.assertNotIn("change_pp",profile)
        ai.compare_scans(new,group(900,.5))
        self.assertEqual(profile["change_pp"],-40)

    def test_timestamp_and_rendering(self):
        now = datetime.now(timezone.utc)
        rows = [dict(camera_id=cid,timestamp=now.isoformat(),count_quality="available",
                     density={d:dict(level="Low") for d in ai.LANES[cid]["lanes"]})
                for cid in ("2701","2702")]
        data = {"woodlands":{"cameras":rows,"towards_jb":56,"towards_sg":48}}
        photos = {"woodlands":[dict(r) for r in rows]}
        def check(time):
            return renderer.matched_traffic(data,photos,time)["woodlands"]
        self.assertEqual(renderer.summarize_group(check(now))["level"],"Low")
        self.assertTrue(check(now+timedelta(minutes=10))["pending"])
        photos["woodlands"][0]["timestamp"] = (now+timedelta(minutes=14)).isoformat()
        self.assertTrue(check(now)["pending"])
