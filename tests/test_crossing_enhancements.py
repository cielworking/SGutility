import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    path = ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class CrossingEnhancementsTests(unittest.TestCase):
    def test_direction_trends_and_stale_gap(self):
        mod = load("render-static-pages.py")
        history = {
            "snapshots": [
                {"timestamp_sgt": "2026-12-20T14:15:00+08:00", "woodlands_to_jb": 50, "woodlands_to_sg": 40},
                {"timestamp_sgt": "2026-12-20T14:29:00+08:00", "woodlands_to_jb": 65, "woodlands_to_sg": 25},
            ]
        }
        t = mod.compute_direction_trends(history, "woodlands", 66, 22, current_ts="2026-12-20T14:30:00+08:00")
        self.assertEqual(t["jb"]["dir"], "up")
        self.assertEqual(t["sg"]["dir"], "down")

        stale = mod.compute_direction_trends(history, "woodlands", 66, 22, current_ts="2026-12-20T17:00:00+08:00")
        self.assertIsNone(stale["jb"])
        self.assertIsNone(stale["sg"])

    def test_panel_weather_and_car_eta_freshness(self):
        mod = load("render-static-pages.py")
        weather = {"sg_rain": {"data": {
            "valid_period": {"start": "2026-12-20T15:30:00+08:00", "end": "2026-12-20T17:30:00+08:00"},
            "forecasts": [
                {"area": "Mandai", "forecast": "Thundery Showers"},
                {"area": "Sungei Kadut", "forecast": "Thundery Showers"},
                {"area": "Woodlands", "forecast": "Thundery Showers"},
                {"area": "Sembawang", "forecast": "Thundery Showers"},
                {"area": "Tuas", "forecast": "Cloudy"},
            ],
        }}}
        w_pill = mod.panel_weather_pill_html(weather, "woodlands")
        w_note = mod.panel_weather_note_html(weather, "woodlands")
        t_pill = mod.panel_weather_pill_html(weather, "tuas")
        self.assertIn("is-forecast", w_pill)
        self.assertIn("Showers till 5:30 pm", w_pill)
        self.assertIn("Mandai → Sembawang", w_note)
        self.assertIn("is-dry", t_pill)
        self.assertIn("No rain · Cloudy", t_pill)

        now = datetime(2026, 12, 20, 7, 30, tzinfo=timezone.utc)
        fresh_eta = {"routes": {
            "woodlands_to_jb": {"minutes": 54, "updated_at": "2026-12-20T07:10:00Z"},
            "woodlands_to_sg": {"minutes": 21, "updated_at": "2026-12-20T07:10:00Z"},
        }}
        stale_eta = {"routes": {
            "woodlands_to_jb": {"minutes": 54, "updated_at": "2026-12-20T04:00:00Z"},
        }}
        self.assertIn("~54m JB · ~21m SG", mod.panel_car_eta_pill_html(fresh_eta, "woodlands", now_utc=now))
        self.assertEqual("", mod.panel_car_eta_pill_html(stale_eta, "woodlands", now_utc=now))

    def test_render_checkpoint_ai_includes_eta_links(self):
        mod = load("render-static-pages.py")
        traffic = {
            "schema": 2,
            "woodlands": {
                "towards_jb": 82, "towards_sg": 20, "total_vehicles": 102,
                "counts": {"car": 80, "motorcycle": 10, "bus": 8, "truck": 4},
                "cameras": [{"camera_id": "2701", "timestamp": "2026-12-20T14:30:00+08:00"}],
            },
        }
        html_out = mod.render_checkpoint_ai(traffic, "woodlands")
        self.assertIn("data-eta-switch=\"car\"", html_out)
        self.assertIn("data-eta-switch=\"bike\"", html_out)
        self.assertNotIn("Maps →", html_out)
        self.assertNotIn("google.com/maps", html_out)

    def test_fetch_crossing_eta_cap_and_polling(self):
        mod = load("fetch-crossing-eta.py")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "crossing-eta.json"
            # Missing key exits 0 without creating file
            self.assertEqual(mod.run(api_key="", path=path), 0)
            self.assertFalse(path.exists())

            # Hard cap blocks calls at 4800/mo
            now = datetime(2026, 12, 20, 7, 0, tzinfo=timezone.utc)  # 15:00 SGT (peak)
            capped = {"month": "2026-12", "monthly_calls": 4798, "last_updated": None, "routes": {}}
            ok, reason = mod.should_poll(capped, now)
            self.assertFalse(ok)
            self.assertIn("cap", reason)

            # Adaptive intervals: car 30m peak (07:00-22:59 SGT) / 120m off-peak
            self.assertEqual(mod.required_interval_minutes(datetime(2026, 12, 20, 7, 0, tzinfo=timezone.utc)), 30)
            self.assertEqual(mod.required_interval_minutes(datetime(2026, 12, 20, 17, 0, tzinfo=timezone.utc)), 120)

            # Mock session updates car routes only & drops legacy bike_routes
            path.write_text(json.dumps({
                "schema": 2, "month": "2026-12", "monthly_calls": 0,
                "bike_routes": {"woodlands_to_jb": {"minutes": 24}},
                "bike_monthly_calls": 8,
            }), encoding="utf-8")

            class FakeSession:
                def post(self, url, json=None, headers=None, timeout=15):
                    assert headers["X-Goog-FieldMask"] == mod.FIELD_MASK
                    assert json["travelMode"] == "DRIVE"
                    return SimpleNamespace(
                        raise_for_status=lambda: None,
                        json=lambda: {"routes": [{"duration": "3240s", "staticDuration": "1080s", "distanceMeters": 13800}]},
                    )

            self.assertEqual(mod.run(api_key="test-key", path=path, now_utc=now, session=FakeSession()), 0)
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["monthly_calls"], 4)
            self.assertNotIn("bike_routes", saved)
            self.assertEqual(saved["routes"]["woodlands_to_jb"]["minutes"], 54)
            self.assertEqual(saved["routes"]["woodlands_to_jb"]["distance_km"], 13.8)


if __name__ == "__main__":
    unittest.main()
