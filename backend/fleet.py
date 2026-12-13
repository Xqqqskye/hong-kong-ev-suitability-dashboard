"""Road routing and repeatable charging reservation experiments."""
import gzip
import heapq
import json
import math
import random
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

SPEED_KMH = 30
BATTERY_KWH = 60
KWH_PER_KM = 0.2
POWER_KW = 50
RESERVE_SOC = 10
TARGET_SOC = 65
ANCHORS = ((835000, 819000), (834000, 816700), (835500, 825800),
           (823000, 835000), (812000, 815700), (835800, 818450),
           (839400, 815700), (830500, 824300), (837400, 833500),
           (842000, 818900), (817800, 830400), (816000, 818000),
           (836850, 819500), (836000, 811800), (848000, 825700),
           (834800, 820100), (837000, 820400), (836000, 820900))
SCENARIOS = ("normal", "peak", "low_battery", "outage")
DATA = Path(__file__).resolve().parent.parent / "data" / "hong_kong.json.gz"


@lru_cache(maxsize=1)
def network():
    with gzip.open(DATA, "rt", encoding="utf-8") as stream:
        data = json.load(stream)
    graph = defaultdict(list)
    for i, (a, b, length, direction, _) in enumerate(data["roads"]):
        if direction in (1, 3):
            graph[a].append((b, length, i, False))
        if direction in (1, 2):
            graph[b].append((a, length, i, True))
    return data, graph


@lru_cache(maxsize=len(ANCHORS))
def routes(origin):
    _, graph = network()
    distances, parents = {origin: 0.0}, {}
    queue = [(0.0, origin)]
    while queue:
        distance, node = heapq.heappop(queue)
        if distance != distances[node]:
            continue
        for target, length, idx, reverse in graph[node]:
            total = distance + length
            if total < distances.get(target, math.inf):
                distances[target] = total
                parents[target] = (node, idx, reverse)
                heapq.heappush(queue, (total, target))
    return distances, parents


def path_to(origin, target, parents, roads):
    sections = []
    while target != origin:
        target, index, reverse = parents[target]
        shape = roads[index][4]
        sections.append(shape[::-1] if reverse else shape)
    return [point for shape in reversed(sections) for point in shape]


@lru_cache(maxsize=1)
def origins():
    data, graph = network()
    nodes = data["nodes"]
    return tuple(min(graph, key=lambda node: (math.dist(anchor, nodes[node]), node))
                 for anchor in ANCHORS)


def availability(stations, scenario, seed):
    rng = random.Random(seed)
    slots = {}
    for station in sorted(stations, key=lambda row: row["id"]):
        busy = [rng.randint(2, 12) for _ in range(station["capacity"])]
        if scenario != "normal":
            busy = [minutes * 3 for minutes in busy]
        if station["id"] == "PLAN-1":
            busy = [0] * station["capacity"]
        slots[station["id"]] = [[(0, minutes)] if minutes else [] for minutes in busy]
    return slots


def candidates_for(vehicle, stations):
    origin, soc = vehicle["origin"], vehicle["soc"]
    distances, _ = routes(origin)
    options = []
    for station in stations:
        target = station["node"]
        if target not in distances:
            continue
        km = distances[target] / 1000
        remaining = soc - km * KWH_PER_KM / BATTERY_KWH * 100
        if remaining < RESERVE_SOC:
            continue
        drive = km / SPEED_KMH * 60
        charge = (TARGET_SOC - remaining) / 100 * BATTERY_KWH / POWER_KW * 60
        options.append((station, drive, charge, km, remaining))
    return options


def assignment(vehicle, option=None, start=None, plug=None):
    data, _ = network()
    origin = vehicle["origin"]
    row = dict(vehicle, xy=data["nodes"][origin], status="unreachable")
    if option is not None:
        station, drive, charge, km, remaining = option
        wait = max(0, start - vehicle["requested_at"] - drive)
        row.update(status="assigned", station_id=station["id"], station=station["name"],
                   plug=plug + 1, start_min=round(start, 2), end_min=round(start + charge, 2),
                   drive_min=round(drive, 2), wait_min=round(wait, 2), charge_min=round(charge, 2),
                   downtime_min=round(start + charge - vehicle["requested_at"], 2),
                   km=round(km, 3), arrival_soc=round(remaining, 2),
                   route=path_to(origin, station["node"], routes(origin)[1], data["roads"]))
    return row


def next_slot(calendars, arrival, duration):
    options = []
    for index, intervals in enumerate(calendars):
        start = arrival
        for begins, ends in intervals:
            if start + duration <= begins:
                break
            start = max(start, ends)
        options.append((start, index))
    return min(options)


def simulate(fleet, slots, options_by_vehicle, policy):
    assignments = []
    for vehicle, candidates in zip(fleet, options_by_vehicle):
        options = []
        for option in candidates:
            station, drive, duration, _, _ = option
            arrival = vehicle["requested_at"] + drive
            start, index = next_slot(slots[station["id"]], arrival, duration)
            wait = start - arrival
            options.append((drive, drive + wait + duration, station["id"], option, start, index))
        result = assignment(vehicle)
        if options:
            metric = 0 if policy == "nearest" else 1
            chosen = min(options, key=lambda o: (o[metric], o[2]))
            _, _, station_id, option, start, index = chosen
            calendar = slots[station_id][index]
            calendar.append((start, start + option[2]))
            calendar.sort()
            result = assignment(vehicle, option, start, index)
        assignments.append(result)
    return summarize(assignments)


def summarize(assignments):
    assigned = [row for row in assignments if row["status"] == "assigned"]
    waits = sorted(row["wait_min"] for row in assigned)
    downtime = sum(row["downtime_min"] for row in assigned)
    return dict(assignments=assignments, metrics=dict(
        assigned=len(assigned), unreachable=len(assignments) - len(assigned),
        mean_downtime_min=round(downtime / len(assigned), 2) if assigned else None,
        p95_wait_min=waits[math.ceil(0.95 * len(waits)) - 1] if waits else None))


def run_experiment(scenario, vehicles, seed, include_candidate):
    from .optimizer import batch_schedule

    data, _ = network()
    rng = random.Random(seed)
    starts = origins()
    fleet = []
    for index in range(vehicles):
        soc = rng.uniform(10.03, 10.28) if scenario == "low_battery" else rng.uniform(14, 31)
        requested_at = index * (2 if scenario == "normal" else 0.2)
        fleet.append(dict(id=f"AV-{index + 1:02}", origin=starts[index % len(starts)],
                          soc=round(soc, 2), requested_at=round(requested_at, 2)))
    closed = []
    if scenario == "outage":
        busiest = sorted(data["stations"], key=lambda station: (-station["capacity"], station["id"]))
        closed = [station["id"] for station in busiest[:5]]
    stations = [station for station in data["stations"] if station["id"] not in closed]
    options = [candidates_for(vehicle, stations) for vehicle in fleet]

    def compare(policy):
        return simulate(fleet, availability(stations, scenario, seed), options, policy)

    results = {mode: compare(mode) for mode in ("nearest", "optimized")}
    results["batch"] = batch_schedule(fleet, availability(stations, scenario, seed), options, results["optimized"])
    if include_candidate:
        expanded = [*stations, data["candidate"]]
        options = [candidates_for(vehicle, expanded) for vehicle in fleet]
        slots = availability(expanded, scenario, seed)
        greedy = simulate(fleet, availability(expanded, scenario, seed), options, "optimized")
        results["expanded"] = batch_schedule(fleet, slots, options, greedy)
    return dict(scenario=scenario, vehicles=vehicles, seed=seed, include_candidate=include_candidate,
                closed_stations=closed, results=results)


def validate(body):
    if not isinstance(body, dict) or set(body) - {"scenario", "vehicles", "seed", "include_candidate"}:
        raise ValueError("Expected scenario, vehicles, seed and include_candidate")
    scenario = body.get("scenario", "peak")
    vehicles = body.get("vehicles", 12)
    seed = body.get("seed", 17)
    candidate = body.get("include_candidate", False)
    if scenario not in SCENARIOS:
        raise ValueError("Unknown scenario")
    if type(vehicles) is not int or not 2 <= vehicles <= 48:
        raise ValueError("vehicles must be an integer from 2 to 48")
    if type(seed) is not int or not 0 <= seed <= 999999:
        raise ValueError("seed must be an integer from 0 to 999999")
    if type(candidate) is not bool or (candidate and network()[0]["candidate"] is None):
        raise ValueError("include_candidate must be a boolean and the candidate must exist")
    return scenario, vehicles, seed, candidate
