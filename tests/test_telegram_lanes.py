import importlib.util
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_sync_module():
    spec = importlib.util.spec_from_file_location(
        "sync_telegram_lanes", ROOT / "scripts" / "sync-telegram-lanes.py"
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


sync_mod = load_sync_module()


class TelegramLaneParserTests(unittest.TestCase):
    def test_parses_exact_and_case_insensitive_codes(self):
        self.assertEqual(sync_mod.parse_lane_codes("TLNFC"), ["TLNFC"])
        self.assertEqual(sync_mod.parse_lane_codes("Trnfc"), ["TRNFC"])
        self.assertEqual(sync_mod.parse_lane_codes("TRNFC"), ["TRNFC"])
        self.assertEqual(sync_mod.parse_lane_codes("WLFC just now"), ["WLFC"])
        self.assertEqual(sync_mod.parse_lane_codes("wr nfc 8.45pm"), ["WRNFC"])
        self.assertEqual(sync_mod.parse_lane_codes("TL-FC"), ["TLFC"])

    def test_parses_two_compatible_lanes_in_one_message(self):
        self.assertEqual(sync_mod.parse_lane_codes("WLNFC WRNFC clear"), ["WLNFC", "WRNFC"])

    def test_ignores_questions_and_requests(self):
        self.assertEqual(sync_mod.parse_lane_codes("Woodlands any FC?"), [])
        self.assertEqual(sync_mod.parse_lane_codes("TLNFC?"), [])
        self.assertEqual(sync_mod.parse_lane_codes("got WLFC now"), [])
        self.assertEqual(sync_mod.parse_lane_codes("TRNFC status update"), [])
        self.assertEqual(sync_mod.parse_lane_codes("Anyone know if WRFC"), [])

    def test_ignores_legend_and_conflicting_codes(self):
        legend = (
            "(TUAS)\nD1 ---> Right\nD2 ---> Left\n"
            "WLNFC - Woodlands Left No Fuel Check\n"
            "WRNFC - Woodlands Right No Fuel Check\n"
            "WLFC - Woodlands Left Fuel Check\n"
            "WRFC - Woodlands Right Fuel Check\n"
            "TLNFC - Tuas Left No Fuel Check\n"
            "TRNFC - Tuas Right No Fuel Check\n"
            "TLFC - Tuas Left Fuel Check\n"
            "TRFC - Tuas Right Fuel Check"
        )
        self.assertEqual(sync_mod.parse_lane_codes(legend), [])
        self.assertEqual(sync_mod.parse_lane_codes("WLFC / WLNFC"), [])
        self.assertEqual(sync_mod.parse_lane_codes("WLFC WRFC TLFC"), [])

    def test_ignores_unrelated_chatter(self):
        self.assertEqual(sync_mod.parse_lane_codes("Tuas vep"), [])
        self.assertEqual(sync_mod.parse_lane_codes("Causeway super jam"), [])
        self.assertEqual(sync_mod.parse_lane_codes(""), [])

    def test_build_ingest_payload_filters_yesterday_and_preserves_timestamps(self):
        date_key, day_start = sync_mod.get_sgt_day_bounds(
            datetime(2026, 12, 15, 13, 30, tzinfo=timezone.utc)
        )
        self.assertEqual(date_key, "2026-12-15")
        day_start_ms = int(day_start.timestamp() * 1000)

        yesterday_ms = day_start_ms - 60_000
        t1 = day_start_ms + 3_600_000
        t2 = day_start_ms + 7_200_000

        payload = sync_mod.build_ingest_payload(
            messages=[
                {"id": 100, "ts_ms": yesterday_ms, "text": "WLFC", "sender_id": 111},
                {"id": 102, "ts_ms": t2, "text": "TRNFC", "sender_id": 222},
                {"id": 101, "ts_ms": t1, "text": "Woodlands any FC?", "sender_id": 333},
                {"id": 103, "ts_ms": t1 + 1000, "text": "TLNFC", "sender_id": 444},
            ],
            date_key=date_key,
            day_start_ms=day_start_ms,
            prev_last_msg_id=99,
        )

        self.assertEqual(payload["mode"], "batch_ingest")
        self.assertEqual(payload["last_tg_msg_id"], 103)
        self.assertEqual(len(payload["reports"]), 2)
        # Sorted chronologically by original message timestamp
        self.assertEqual(payload["reports"][0]["code"], "TLNFC")
        self.assertEqual(payload["reports"][0]["ts"], t1 + 1000)
        self.assertEqual(payload["reports"][1]["code"], "TRNFC")
        self.assertEqual(payload["reports"][1]["ts"], t2)
        # Sender ID is hashed, never raw
        self.assertNotEqual(payload["reports"][0]["sender_hash"], "444")
        self.assertEqual(len(payload["reports"][0]["sender_hash"]), 12)

    def test_multi_group_parsing_and_channel_post_keys(self):
        self.assertEqual(
            sync_mod.parse_group_refs("-1001268426597, @sgcheckpoint , -1001268426597"),
            ["-1001268426597", "@sgcheckpoint"],
        )
        date_key, day_start = sync_mod.get_sgt_day_bounds(
            datetime(2026, 12, 15, 13, 55, tzinfo=timezone.utc)
        )
        day_start_ms = int(day_start.timestamp() * 1000)
        payload = sync_mod.build_ingest_payload(
            messages=[
                {"id": 500, "group_key": "grpA", "ts_ms": day_start_ms + 1000, "text": "TRNFC", "sender_id": 1},
                {"id": 500, "group_key": "chanB", "ts_ms": day_start_ms + 2000, "text": "TRNFC", "sender_id": None, "is_channel_post": True},
            ],
            date_key=date_key,
            day_start_ms=day_start_ms,
        )
        self.assertEqual(len(payload["reports"]), 2)
        self.assertEqual(payload["reports"][0]["msg_key"], "grpA:500")
        self.assertEqual(payload["reports"][1]["msg_key"], "chanB:500")
        self.assertEqual(payload["reports"][1]["sender_hash"], "")
        self.assertEqual(payload["last_tg_msg_ids"], {"grpA": 500, "chanB": 500})


if __name__ == "__main__":
    unittest.main()
