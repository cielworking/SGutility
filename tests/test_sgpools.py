import importlib.util
import json
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


sgpools = module("update_sgpools", "update-sgpools.py")


def fixture(winning, additional, date="Thu, 12 Nov 2026", draw="4234"):
    cells = "".join(
        f'<td class="win{index}">{number}</td>'
        for index, number in enumerate(winning, 1)
    )
    return BeautifulSoup(
        f"""
        <li>
          <table><tr><th class="drawDate">{date}</th><th class="drawNumber">Draw No. {draw}</th></tr></table>
          <table><tr>{cells}</tr></table>
          <table><tr><td class="additional">{additional}</td></tr></table>
        </li>
        """,
        "html.parser",
    ).find("li")


class TotoParserTests(unittest.TestCase):
    def test_date_day_is_not_treated_as_a_winning_number(self):
        block = fixture(["17", "24", "30", "31", "44", "49"], "32")
        winning, additional = sgpools.parse_toto_block(block)
        self.assertEqual(winning, ["17", "24", "30", "31", "44", "49"])
        self.assertEqual(additional, "32")
        self.assertNotIn("12", winning)

    def test_single_digit_winning_and_additional_numbers(self):
        block = fixture(["7", "11", "19", "28", "35", "42"], "3")
        winning, additional = sgpools.parse_toto_block(block)
        self.assertEqual(winning, ["7", "11", "19", "28", "35", "42"])
        self.assertEqual(additional, "3")

    def test_repeated_winning_number_is_rejected(self):
        block = fixture(["7", "7", "19", "28", "35", "42"], "3")
        with self.assertRaises(RuntimeError):
            sgpools.parse_toto_block(block)

    def test_additional_matching_winning_number_is_rejected(self):
        block = fixture(["7", "11", "19", "28", "35", "42"], "42")
        with self.assertRaises(RuntimeError):
            sgpools.parse_toto_block(block)

    def test_out_of_range_number_is_rejected(self):
        block = fixture(["7", "11", "19", "28", "35", "50"], "3")
        with self.assertRaises(RuntimeError):
            sgpools.parse_toto_block(block)


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.responses = {
            "/4d": ["<li><table><tr>" + "<td>0123</td>" * 23 + "</tr></table></li>"],
            "/toto": [str(fixture(["7", "11", "19", "28", "35", "42"], "3"))],
            "/next": ["Next Jackpot $2,000,000 Next Draw Mon, 07 Dec 2026"],
        }
        responses = self.responses

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = responses[self.path].pop(0)
                if body is None:
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body.encode())

            def log_message(self, *_args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        base_url = f"http://127.0.0.1:{server.server_port}"
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.output = Path(directory) / "sgpools-results.json"
        self.enterContext(patch.multiple(
            sgpools,
            FOUR_D_DATA_URL=f"{base_url}/4d",
            TOTO_DATA_URL=f"{base_url}/toto",
            TOTO_NEXT_URL=f"{base_url}/next",
            OUTPUT_FILE=self.output,
        ))

    def test_retries_a_disconnect_and_writes_results(self):
        self.responses["/4d"].insert(0, None)
        sgpools.main()
        result = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(result["four_d"]["first_prize"], "0123")
        self.assertEqual(result["toto"]["next_jackpot_amount"], 2_000_000)

    def test_exhausted_retries_preserve_snapshot_when_next_draw_is_unavailable(self):
        original = (ROOT / "data" / "sgpools-results.json").read_bytes()
        self.output.write_bytes(original)
        self.responses["/next"] = [None] * 4
        sgpools.main()
        self.assertEqual(self.output.read_bytes(), original)
        self.assertEqual(self.responses["/next"], [])

    def test_exhausted_retries_fail_when_there_is_no_snapshot(self):
        self.responses["/4d"] = [None] * 4
        with self.assertRaises(requests.ConnectionError):
            sgpools.main()
        self.assertFalse(self.output.exists())
        self.assertEqual(self.responses["/4d"], [])


if __name__ == "__main__":
    unittest.main()
