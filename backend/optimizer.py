"""Batch vehicle-to-station assignment with cumulative plug capacity."""
import math
from collections import defaultdict

from ortools.sat.python import cp_model

from .fleet import assignment, summarize

TICKS_PER_MINUTE = 100
OPTIONS_PER_VEHICLE = 5


def batch_schedule(fleet, slots, options, baseline):
    model = cp_model.CpModel()
    station_intervals = defaultdict(list)
    choices = []
    completion = []
    horizon = math.ceil(max((row.get("end_min", 0) for row in baseline["assignments"]), default=0)
                        * TICKS_PER_MINUTE) + 60 * TICKS_PER_MINUTE
    for index, (vehicle, candidates, greedy) in enumerate(zip(fleet, options, baseline["assignments"])):
        if not candidates:
            continue
        requested = vehicle["requested_at"]
        def initial_completion(option):
            station, drive, duration, *_ = option
            release = min((plug[-1][1] if plug else 0) for plug in slots[station["id"]])
            return max(requested + drive, release) + duration, station["id"]
        retained = sorted(candidates, key=initial_completion)[:OPTIONS_PER_VEHICLE]
        if all(option[0]["id"] != greedy["station_id"] for option in retained):
            retained.append(next(option for option in candidates if option[0]["id"] == greedy["station_id"]))
        selected = []
        vehicle_ends = []
        for option in retained:
            station, drive, duration, *_ = option
            key = f"{index}_{station['id']}"
            use = model.new_bool_var("use_" + key)
            earliest = math.ceil((requested + drive) * TICKS_PER_MINUTE)
            duration_ticks = math.ceil(duration * TICKS_PER_MINUTE)
            if earliest + duration_ticks > horizon:
                continue
            start = model.new_int_var(earliest, horizon - duration_ticks, "start_" + key)
            end = model.new_int_var(0, horizon, "end_" + key)
            interval = model.new_optional_interval_var(start, duration_ticks, end, use, "charge_" + key)
            model.add(end == 0).only_enforce_if(use.Not())
            min_release = min((schedule[-1][1] if schedule else 0) for schedule in slots[station["id"]])
            model.add(start >= math.ceil(min_release * TICKS_PER_MINUTE)).only_enforce_if(use)
            station_intervals[station["id"]].append(interval)
            choices.append((index, option, use, start, duration_ticks))
            selected.append(use)
            vehicle_ends.append(end)
            hint_present = station["id"] == greedy["station_id"]
            model.add_hint(use, int(hint_present))
            if hint_present:
                model.add_hint(start, max(earliest, math.ceil(greedy["start_min"] * TICKS_PER_MINUTE)))
        if not selected:
            return dict(baseline, solver_status="baseline_fallback")
        model.add_exactly_one(selected)
        earliest_end = math.ceil(min(initial_completion(option)[0] for option in retained) * TICKS_PER_MINUTE)
        finish = model.new_int_var(earliest_end, horizon, f"finish_{index}")
        model.add(finish == sum(vehicle_ends))
        completion.append(finish)

    if not choices:
        return dict(baseline, solver_status="no_reachable_vehicles")

    for station, intervals in station_intervals.items():
        for plug, schedule in enumerate(slots[station]):
            if schedule:
                ends = round(schedule[-1][1] * TICKS_PER_MINUTE)
                intervals.append(model.new_fixed_size_interval_var(0, ends, f"busy_{station}_{plug}"))
        model.add_cumulative(intervals, [1] * len(intervals), len(slots[station]))

    model.minimize(sum(completion))
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_deterministic_time = 0.3
    solver.parameters.max_time_in_seconds = 3
    status = solver.solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return dict(baseline, solver_status="baseline_fallback")

    scheduled = sorted((solver.value(start), index, option, duration)
                       for index, option, use, start, duration in choices if solver.boolean_value(use))
    plug_release = {station: [round(plug[-1][1] * TICKS_PER_MINUTE) if plug else 0 for plug in plugs]
                    for station, plugs in slots.items()}
    assignments = [assignment(vehicle) for vehicle in fleet]
    for start, index, option, duration in scheduled:
        releases = plug_release[option[0]["id"]]
        plug = min(range(len(releases)), key=releases.__getitem__)
        if releases[plug] > start:
            raise RuntimeError("Solver schedule exceeded station capacity")
        releases[plug] = start + duration
        assignments[index] = assignment(fleet[index], option, start / TICKS_PER_MINUTE, plug)
    result = summarize(assignments)
    if result["metrics"]["mean_downtime_min"] > baseline["metrics"]["mean_downtime_min"]:
        return dict(baseline, solver_status="baseline_selected")
    return dict(result, solver_status=solver.status_name(status).lower())
