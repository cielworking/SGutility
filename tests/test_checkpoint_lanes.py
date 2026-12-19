import unittest
from test_checkpoint_glare import load


class LaneTests(unittest.TestCase):
    def setUp(self):
        self.mod = load("analyze-checkpoints.py")

    def test_local_hour_and_age(self):
        self.assertTrue(self.mod.is_night("2026-12-19T11:00:00Z"))
        self.assertFalse(self.mod.is_night("2026-12-19T07:00:00+08:00"))
        self.assertFalse(self.mod.fresh("2020-01-01T01:00:00Z"))
        self.assertFalse(self.mod.fresh("2099-01-01T01:00:00Z"))
        self.assertFalse(self.mod.fresh("bad"))

    def test_approaches_never_substitute(self):
        for group, cid in [("woodlands", "2704"), ("tuas", "4712")]:
            self.assertEqual(self.mod.select_dashboard_cameras([{"camera_id": cid}], group), [])

    def test_fixed_divider_exclusions(self):
        for x, y in [(1715, 700), (1250, 540), (280, 280)]:
            for stamp in ("2026-12-19T12:00:00+08:00", "2026-12-19T02:00:00+08:00"):
                self.assertEqual(self.mod.classify_direction("4703", x, y, 1920, 1080, stamp), "ignored")

    def test_queue_has_no_counts(self):
        cam = self.mod.camera_result("2702", "2026-12-19T02:00:00+08:00",
                                     {"towards_jb": "Queue likely", "towards_sg": "Smooth"},
                                     [("towards_jb", 2), ("towards_sg", 2)])
        self.assertIsNone(cam["towards_jb"])
        self.assertEqual(cam["towards_sg"], 1)
        self.assertIsNone(cam["counts"])
        self.assertIsNone(cam["total_vehicles"])

    def test_sparse_trucks_do_not_make_a_dense_queue(self):
        from PIL import Image
        img = Image.linear_gradient("L").resize((1920, 1080)).convert("RGB")
        status = self.mod.lane_status(img, "2701", "towards_jb",
                                     [(x, 40, x+90, 432) for x in range(0, 768, 96)], False)
        self.assertNotEqual(status, "Heavy")

    def test_daylight_is_not_night_glare(self):
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (1920, 1080), (60, 60, 60))
        ImageDraw.Draw(img).polygon(self.mod.TUAS_4713_VIADUCT_DECK, fill=(215, 215, 215))
        self.assertFalse(self.mod.has_4713_viaduct_glare(img, night=False))

    def test_night_density_needs_dark_reference_and_support(self):
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (768, 432), (60, 60, 60))
        draw = ImageDraw.Draw(img)
        for y in range(0, 432, 8):
            draw.line((0, y, 767, y), fill="white")
        boxes = [(300, 350, 310, 360)] * 30
        status = self.mod.lane_status
        self.assertEqual(status(img, "2701", "towards_sg", boxes, True), "Heavy")
        self.assertEqual(status(img, "2701", "towards_sg", boxes[:-1], True), "Queue likely")
        draw.rectangle((300, 30, 399, 129), fill="white")
        self.assertNotEqual(status(img, "2701", "towards_sg", boxes, True), "Heavy")

    def test_glare_requires_local_brightness_and_vehicle_support(self):
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (768, 432), (60, 60, 60))
        ImageDraw.Draw(img).rectangle((480, 0, 767, 300), fill=(225, 225, 225))
        self.assertTrue(self.mod.sustained_glare(img))
        self.assertFalse(self.mod.sustained_glare(Image.new("RGB", img.size, "white")))

    def test_coach_containment_and_wet_reflections(self):
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (960, 540))
        draw = ImageDraw.Draw(img)
        for x in (370, 390):
            draw.rectangle((x, 58, x+5, 63), fill="white")
            draw.rectangle((x, 70, x+5, 96), fill="white")
        buses = [("towards_sg", [1280, 192, 1512, 342], .8, 5),
                 ("towards_sg", [1420, 264, 1518, 358], .7, 5)]
        result = self.mod.bridge_night(img, buses, [])
        self.assertEqual(len(result), 2)
        self.assertEqual(sum(b[0] < 760 < b[2] for _, b, _, _ in result), 1)

    def test_partial_when_different_directions_are_limited(self):
        from unittest.mock import patch
        rows = [self.mod.camera_result(cid, None, dict(towards_jb=jb, towards_sg=sg), [])
                for cid, jb, sg in [("2701", "Smooth", "Queue likely"), ("2702", "Queue likely", "Smooth")]]
        with patch.object(self.mod, "analyze_camera", side_effect=rows):
            group = self.mod.analyze_checkpoint_group(None, rows)
        self.assertEqual(group["status"], "Partial")
        self.assertIsNone(group["total_vehicles"])

    def test_queue_likely_only_with_nearby_detections(self):
        from PIL import Image, ImageDraw
        from unittest.mock import patch
        import io
        from types import SimpleNamespace
        image = Image.new("RGB", (1920, 1080), (60, 60, 60))
        ImageDraw.Draw(image).polygon(self.mod.TUAS_4713_VIADUCT_DECK, fill=(240, 240, 240))
        data = io.BytesIO()
        image.save(data, format="JPEG")
        response = SimpleNamespace(content=data.getvalue(), raise_for_status=lambda: None)
        cam = {"camera_id": "4713", "timestamp": "2026-12-19T20:00:00+08:00",
               "image": "https://images.data.gov.sg/4713.jpg"}
        for n, state in [(3, "Uncertain"), (4, "Queue likely")]:
            boxes = [[1300 + i*40, 395, 1330 + i*40, 430] for i in range(n)]
            with (
                patch.object(self.mod, "fresh", return_value=True),
                patch.object(self.mod.requests, "get", return_value=response),
                patch.object(self.mod, "detect_vehicles", return_value=(boxes, [.9]*n, [2]*n)),
            ):
                result = self.mod.analyze_camera(None, cam, None)
            self.assertEqual(result["towards_jb_status"], state)
            self.assertIsNone(result["towards_jb"])
            self.assertIsNone(result["counts"])
