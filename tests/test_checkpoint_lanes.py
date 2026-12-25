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

    def test_density_labels_keep_real_counts_including_zero(self):
        for level in ("Low", "Medium", "Heavy"):
            with self.subTest(level=level):
                cam = self.mod.camera_result("2701", None, {"towards_jb":level, "towards_sg":level},
                                             [("towards_jb", 2)])
                self.assertEqual(cam["towards_jb"], 1)
                self.assertEqual(cam["towards_sg"], 0)
                self.assertEqual(cam["total_vehicles"], 1)
                self.assertEqual(cam["counts"]["car"], 1)

    def test_tuas_outbound_alone_is_not_a_two_way_reading(self):
        from unittest.mock import patch
        bridge = self.mod.camera_result("4703", None, {"towards_jb":"Unavailable",
                                         "towards_sg":"Unavailable"}, [], "glare")
        outbound = self.mod.camera_result("4713", None, {"towards_jb":"Heavy"}, [("towards_jb", 2)] * 6)
        for rows in ([bridge, outbound], [outbound]):
            with self.subTest(rows=len(rows)), patch.object(self.mod, "analyze_camera", side_effect=rows):
                group = self.mod.analyze_checkpoint_group(None, rows)
                self.assertEqual(group["status"], "Unavailable")
                for key in ("counts", "total_vehicles", "weighted_load", "towards_sg", "towards_jb"):
                    self.assertIsNone(group[key], key)
                self.assertEqual(group["cameras"][-1]["towards_jb"], 6)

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

    def test_partial_falls_back_to_available_cameras(self):
        from unittest.mock import patch
        rows = [
            dict(camera_id="2701", timestamp=None, count_quality="available", total_vehicles=10,
                 towards_jb=4, towards_sg=6, towards_jb_status="Low", towards_sg_status="Low",
                 counts=dict(car=8, motorcycle=2, bus=0, truck=0)),
            dict(camera_id="2702", timestamp=None, count_quality="stale", total_vehicles=None,
                 towards_jb=None, towards_sg=None, towards_jb_status="Unavailable", towards_sg_status="Unavailable",
                 counts=None),
        ]
        with patch.object(self.mod, "analyze_camera", side_effect=rows):
            group = self.mod.analyze_checkpoint_group(None, rows)
        self.assertEqual(group["status"], "Low")
        self.assertEqual(group["total_vehicles"], 10)
        self.assertEqual(group["towards_jb"], 4)
        self.assertEqual(group["towards_sg"], 6)

    def test_traffic_level_thresholds(self):
        self.assertEqual(self.mod.traffic_level(0), "Low")
        self.assertEqual(self.mod.traffic_level(35), "Low")
        self.assertEqual(self.mod.traffic_level(36), "Medium")
        self.assertEqual(self.mod.traffic_level(75), "Medium")
        self.assertEqual(self.mod.traffic_level(76), "Heavy")
        self.assertEqual(self.mod.busiest_level("Low", "Heavy"), "Heavy")
        self.assertEqual(self.mod.busiest_level("Low", "Medium"), "Medium")
