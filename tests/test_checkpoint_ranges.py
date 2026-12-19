import unittest
from test_checkpoint_glare import load


class RangeTests(unittest.TestCase):
    def test_static_and_travel(self):
        renderer = load("render-static-pages.py")
        for status, count, expected in [
            ("Smooth", 0, "Clear · 0"), ("Moderate", 7, "Building up · &lt;10"),
            ("Heavy", 32, "Long queue · ~30+"), ("Queue likely", None, "Headlights seen"),
            ("Uncertain", 77, "Check photo"), ("Heavy", None, "Check photo")
        ]:
            cam = dict(camera_id="4713", timestamp=renderer.datetime.now(renderer.timezone.utc).isoformat(),
                       towards_jb=count, towards_jb_status=status, towards_jb_bike_status="Moderate")
            if status == "Queue likely":
                cam["count_quality"] = "glare"
            group = {"cameras": [cam]}
            for markup in (renderer.saved_lanes(group), renderer.camera_views({}, "tuas", {"tuas": group})):
                self.assertIn(expected, markup)
                self.assertIn("To JB", markup)
                if status != "Queue likely":
                    self.assertIn("Bikes", markup)
                    self.assertIn("Building up", markup)
                else:
                    self.assertNotIn("Limited view", markup)
                self.assertNotRegex(markup, r" detected| est\.|Est\. mix")

    def test_motorcycle_evidence(self):
        from PIL import Image, ImageDraw
        a = load("analyze-checkpoints.py")
        im = Image.new("RGB", (1920, 1080), "#535353")
        draw = ImageDraw.Draw(im)
        for y in range(150, 870, 80):
            draw.rectangle((385, y, 389, y+25), fill="white")
            draw.rectangle((367, y, 371, y+31), fill="#ff8278")
            draw.ellipse((810, y, 818, y+7), fill="white")
        self.assertFalse(a.bke_lamps(im, "towards_sg", []))
        self.assertFalse(a.bke_lamps(im, "towards_jb", []))
        for y in range(150, 870, 80):
            draw.rectangle((355, y-11, 365, y+8), fill="black")
            draw.rectangle((358, y, 362, y+4), fill="#ff8278")
        self.assertGreaterEqual(len(a.bke_lamps(im, "towards_sg", [])), 6)
        self.assertEqual(a.bike_status(im, "2701", "towards_sg", [], [], True), "Uncertain")

    def test_independent_bike_flow(self):
        from PIL import Image, ImageDraw
        a = load("analyze-checkpoints.py")
        im = Image.new("RGB", (1920, 1080), "#666666")
        draw = ImageDraw.Draw(im)
        for y in range(0, 1080, 12):
            draw.line((0, y, 1919, y), fill="white", width=3)
        boxes = [(145, y-6, 150, y) for y in range(15, 400, 15)]
        args = (im, "2702", "towards_sg")
        self.assertEqual(a.bike_status(*args, boxes, [], False), "Heavy")
        self.assertEqual(a.lane_status(*args, [], False), "Smooth")
        self.assertEqual(a.bike_status(*args, [], boxes, False), "Smooth")
        self.assertEqual(a.bike_status(*args, boxes[:6], [], False), "Smooth")
        self.assertEqual(a.bike_status(*args, boxes[::4], [], False), "Moderate")

        # The JB rider pass can corroborate bikes across the Second Link at night.
        self.assertEqual(a.bike_status(im, "4703", "towards_jb", boxes[::4], [], True), "Moderate")
        self.assertEqual(a.bike_status(im, "4703", "towards_jb", boxes[:2], [], True), "Uncertain")

    def test_4703_only_sustained_headlight_stream(self):
        import numpy as np
        from PIL import Image
        analyzer = load("analyze-checkpoints.py")
        im = Image.new("RGB", (768, 432), (60, 60, 60))
        gray, mask, axis, bins = analyzer.lane_pixels(im, "4703", "towards_sg", True)
        boxes = [(x, 20, x+8, 30) for x in range(150, 700, 80)]
        for bands, count, expected in [([1,3,5,7],7,"Smooth"), ([3,4,5,6,7],7,"Moderate"),
                                       ([3,4,5,6,7],3,"Smooth"), ([],0,"Smooth")]:
            pixels = gray.copy()
            pixels[::8] = 115
            for band in bands:
                indices = np.flatnonzero(mask & (axis >= bins[band]) & (axis < bins[band+1]))
                pixels.flat[indices[::20]] = 250
            self.assertEqual(analyzer.lane_status(Image.fromarray(pixels), "4703", "towards_sg",
                                                  boxes[:count], True), expected)
