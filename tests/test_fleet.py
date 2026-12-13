import json
import tempfile
import unittest
from collections import defaultdict
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend.app import handler_for, initialize
from backend.fleet import run_experiment


class FleetTest(unittest.TestCase):
    def test_replay_and_no_overlapping_reservations(self):
        result = run_experiment("peak", 48, 17, True)
        self.assertEqual(result, run_experiment("peak", 48, 17, True))
        for name, strategy in result["results"].items():
            calendar = defaultdict(list)
            for row in strategy["assignments"]:
                if row["status"] == "assigned":
                    self.assertGreaterEqual(row["arrival_soc"], 10)
                    calendar[row["station_id"], row["plug"]].append((row["start_min"], row["end_min"]))
            if name == "nearest":
                self.assertTrue(any(len(intervals) > 1 for intervals in calendar.values()))
            for intervals in calendar.values():
                intervals.sort()
                for (_, end), (start, _) in zip(intervals, intervals[1:]):
                    self.assertLessEqual(end, start)

    def test_default_comparison_and_low_battery(self):
        peak = run_experiment("peak", 12, 17, True)["results"]
        self.assertLess(peak["optimized"]["metrics"]["mean_downtime_min"],
                        peak["nearest"]["metrics"]["mean_downtime_min"])
        self.assertIn("PLAN-1", [r.get("station_id") for r in peak["expanded"]["assignments"]])
        low = run_experiment("low_battery", 12, 17, False)["results"]
        self.assertGreater(low["optimized"]["metrics"]["unreachable"], 0)

    def test_http_serves_dashboard_network_and_dispatch(self):
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "test.sqlite3"
            initialize(db_path)
            with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(db_path)) as server:
                thread = Thread(target=server.serve_forever)
                thread.start()
                base = f"http://127.0.0.1:{server.server_port}"
                try:
                    with urlopen(base + "/", timeout=5) as response:
                        self.assertIn(b"/app.js", response.read())
                    with urlopen(base + "/api/v1/network", timeout=5) as response:
                        self.assertGreater(len(json.load(response)["stations"]), 1)
                    endpoint = base + "/api/v1/dispatch"
                    with urlopen(Request(endpoint, data=b'{"vehicles":2}'), timeout=5) as response:
                        self.assertEqual(json.load(response)["vehicles"], 2)
                    with self.assertRaises(HTTPError) as caught:
                        urlopen(Request(endpoint, data=b'{"vehicles":true}'), timeout=5)
                    with caught.exception as error:
                        self.assertEqual(error.code, 400)
                        self.assertEqual(json.load(error)["error"], "invalid_request")
                finally:
                    server.shutdown()
                    thread.join()
