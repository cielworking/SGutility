import unittest
from test_checkpoint_glare import load


class RangeTests(unittest.TestCase):
    def test_static_and_travel(self):
        renderer = load("render-static-pages.py")
        for status, count, expected in [
            ("Smooth", 0, "&lt;15 est."), ("Smooth", 14, "&lt;15 est."),
            ("Moderate", 7, "~15–40 est."), ("Smooth", 15, "~15–40 est."),
            ("Heavy", 32, "50+ est."), ("Moderate", 50, "50+ est."),
            ("Queue likely", 79, None), ("Uncertain", 77, None), ("Heavy", None, None)
        ]:
            cam = dict(camera_id="4713", timestamp=renderer.datetime.now(renderer.timezone.utc).isoformat(),
                       towards_jb=count, towards_jb_status=status)
            if status == "Queue likely":
                cam["count_quality"] = "glare"
            group = {"cameras": [cam]}
            for markup in (renderer.saved_lanes(group), renderer.camera_views({}, "tuas", {"tuas": group})):
                if expected:
                    self.assertIn(expected, markup)
                else:
                    self.assertNotIn('class="lane-count"', markup)
                if status == "Queue likely":
                    self.assertIn("Camera glare", markup)
                self.assertNotIn(" detected", markup)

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
