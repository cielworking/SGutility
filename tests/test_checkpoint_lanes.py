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
