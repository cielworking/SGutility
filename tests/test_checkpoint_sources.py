import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_checkpoint_glare import load


class CameraTests(unittest.TestCase):
    def test_no_frames_is_unavailable(self):
        analyzer = load("analyze-checkpoints.py")
        for cameras in ([], [{"camera_id": "2701", "image": "invalid"}]):
            group = analyzer.analyze_checkpoint_group(None, cameras)
            self.assertEqual(group["status"], "Unavailable")
            for key in ("total_vehicles", "towards_sg", "towards_jb", "weighted_load", "counts"):
                self.assertIsNone(group[key])

    def test_empty_snapshot_never_renders_smooth(self):
        renderer = load("render-static-pages.py")
        data = {key: {"status": "Smooth", "cameras": []} for key in ("woodlands", "tuas")}
        for output in (renderer.render_checkpoint_ai(data, "tuas"), renderer.render_travel_advisor(data),
                       renderer.render_travel_briefing({}, data, {})):
            self.assertNotIn("Smooth", output)

    def test_merge_and_preserve(self):
        updater = load("update-checkpoints.py")
        prefix = 'https://datamall.lta.gov.sg/trafficsmart/images/'
        html = ''.join(f'<img src="{prefix}{cid}_0913_20261218091400_d32dcd.jpg">' for cid in ("2701", "2702", "4703"))
        gov = {"camera_id": "2702", "timestamp": "2026-12-18T09:15:00+08:00",
               "image": "https://images.data.gov.sg/api/traffic-images/test.jpg"}
        def response(url, **kwargs):
            result = Mock(text=html)
            result.json.return_value = {"items": [{"cameras": [gov] if html else []}]}
            return result
        with tempfile.TemporaryDirectory() as tmp, patch.object(updater.requests, "get", response):
            updater.OUTPUT_FILE = Path(tmp) / "data.json"
            updater.main()
            data = json.loads(updater.OUTPUT_FILE.read_text())
            self.assertEqual(len(data["woodlands"]), 2)
            self.assertEqual(data["woodlands"][0]["timestamp"], "2026-12-18T09:14:00+08:00")
            self.assertEqual(data["woodlands"][1]["image"], gov["image"])
            html = ""
            updater.main()
            self.assertEqual(json.loads(updater.OUTPUT_FILE.read_text()), data)

    def test_refresh_delayed_camera_set(self):
        updater = load("update-checkpoints.py")
        now = updater.datetime(2026,12,22,1,46,tzinfo=updater.SGT)
        frames = {}
        def camera(cid, minutes):
            return dict(camera_id=cid, image="https://images.data.gov.sg/api/traffic-images/test.jpg",
                        timestamp=(now-updater.timedelta(minutes=minutes)).isoformat())
        updater.merge(frames,camera("2701",1))
        updater.merge(frames,camera("2702",20))
        payload = {"items":[{"cameras":[camera("2701",12),camera("2702",2),camera("4703",1),camera("4713",1)]}]}
        with patch.object(updater.requests,"get") as get:
            get.return_value.json.return_value=payload
            updater.refresh_delayed_frames(frames,now)
            updater.refresh_delayed_frames(frames,now)
            self.assertEqual(get.call_count,1)
            self.assertEqual(frames["2701"]["timestamp"],camera("2701",1)["timestamp"])
            self.assertEqual(frames["2702"]["timestamp"],camera("2702",2)["timestamp"])
