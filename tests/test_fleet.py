import gzip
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
from backend.optimizer import batch_schedule
from unittest.mock import patch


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
        self.assertLessEqual(peak["batch"]["metrics"]["mean_downtime_min"],
                             peak["optimized"]["metrics"]["mean_downtime_min"])
        self.assertIn("solver_status", peak["expanded"])
        low = run_experiment("low_battery", 12, 17, False)["results"]
        self.assertGreater(low["optimized"]["metrics"]["unreachable"], 0)

    def test_batch_reserves_scarce_station_for_vehicle_without_alternative(self):
        a, b = {"id": "A"}, {"id": "B"}
        fleet = [{"id": "flex", "requested_at": 0}, {"id": "limited", "requested_at": 0}]
        options = [[(a, 0, 20, 0, 20), (b, 2, 20, 1, 20)], [(a, 0, 20, 0, 20)]]
        baseline = {"assignments": [{"station_id": "A", "start_min": 0, "end_min": 20},
                                    {"station_id": "A", "start_min": 20, "end_min": 40}],
                    "metrics": {"mean_downtime_min": 30}}

        def row(vehicle, option=None, start=None, plug=None):
            if option is None:
                return {"status": "unreachable"}
            station, drive, duration, *_ = option
            return {"status": "assigned", "station_id": station["id"],
                    "downtime_min": start + duration, "wait_min": start - drive}

        with patch("backend.optimizer.assignment", side_effect=row):
            result = batch_schedule(fleet, {"A": [[]], "B": [[]]}, options, baseline)
        self.assertEqual(result["solver_status"], "optimal")
        self.assertEqual([r["station_id"] for r in result["assignments"]], ["B", "A"])
        self.assertEqual(result["metrics"]["mean_downtime_min"], 21)

    def test_station_outage_applies_to_every_policy(self):
        result = run_experiment("outage", 12, 17, False)
        self.assertEqual(len(result["closed_stations"]), 5)
        for policy in result["results"].values():
            self.assertTrue(all(r.get("station_id") not in result["closed_stations"]
                                for r in policy["assignments"]))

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
                    request = Request(base + "/api/v1/network", headers={"Accept-Encoding": "gzip"})
                    with urlopen(request, timeout=15) as response:
                        self.assertEqual(response.headers["Content-Encoding"], "gzip")
                        network = json.loads(gzip.decompress(response.read()))
                        self.assertGreater(len(network["stations"]), 400)
                        self.assertGreater(network["bounds"][2] - network["bounds"][0], 50000)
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
