"""Export the territory-wide dispatch dataset with ArcGIS Pro Python."""
import argparse
import gzip
import json
import math
from pathlib import Path
import arcpy
from osgeo import ogr
from scipy.spatial import cKDTree


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gdb", type=Path, help="GEOG7302_storymap.gdb")
    parser.add_argument("output", type=Path)
    parser.add_argument("--suitability", type=Path, help="charger_del raster")
    args = parser.parse_args()
    print("Exporting Hong Kong road and charging station records", flush=True)
    for name in ("HK_Roads", "HK_EV_Chargers"):
        if arcpy.Describe(str(args.gdb / name)).spatialReference.factoryCode != 2326:
            raise ValueError(f"{name} must be EPSG:2326")
    nodes, roads, node_ids, ground = [], [], {}, set()

    def node(point):
        key = tuple(round(v * 5) for v in point)
        if key not in node_ids:
            node_ids[key] = len(nodes)
            nodes.append(point)
        return node_ids[key]

    source = ogr.Open(str(args.gdb))
    for row in source.GetLayerByName("HK_Roads"):
        direction = row["TRAVEL_DIRECTION"]
        geometry = row.GetGeometryRef()
        if geometry is None or direction not in (1, 2, 3):
            continue
        parts = list(geometry) if geometry.GetGeometryCount() else [geometry]
        for part in parts:
            if "CURVE" in part.GetGeometryName():
                part = part.GetLinearGeometry()
            path = [(round(p[0], 2), round(p[1], 2)) for p in part.GetPoints()]
            if len(path) < 2:
                continue
            length = round(sum(math.dist(p, q) for p, q in zip(path, path[1:])), 2)
            if not length:
                continue
            a, b = node(path[0]), node(path[-1])
            if a == b:
                continue
            roads.append([a, b, length, direction, path])
            if row["ELEVATION"] == 0:
                ground.update((a, b))
    print(f"Read {len(roads)} traversable road parts", flush=True)

    ground = sorted(ground)
    tree = cKDTree([nodes[i] for i in ground])

    def snap(point):
        distance, index = tree.query(point)
        return ground[index], round(float(distance), 1)

    stations = []
    columns = ["OID@", "LOCATION_SC", "LOCATION_EN", "Total_Num", "QUICK_CCS_DC_COMBO_no",
               "FAST_CCS_DC_COMBO_no", "SHAPE@XY"]
    with arcpy.da.SearchCursor(str(args.gdb / "HK_EV_Chargers"), columns, sql_clause=(None, "ORDER BY OBJECTID")) as rows:
        for oid, name, english, total, quick, fast, point in rows:
            capacity = int(quick or 0) + int(fast or 0)
            if not point or capacity <= 0:
                continue
            nearest, distance = snap(point)
            if distance <= 150:
                stations.append(dict(id=f"HK-{oid}", name=name or english, node=nearest,
                                     xy=[round(v, 2) for v in point], snap_m=distance,
                                     capacity=capacity, reported_total=total))

    candidate = None
    if args.suitability:
        print(f"Sampling candidate parking lots near {len(stations)} CCS stations", flush=True)
        raster = arcpy.Raster(str(args.suitability))
        raster_crs = raster.spatialReference
        if raster_crs.type != "Projected" or raster_crs.name == "Unknown":
            raise ValueError("Suitability raster needs a known projected coordinate system")
        parking = str(args.gdb / "HK_CarParks_merged")
        if arcpy.Describe(parking).spatialReference.factoryCode != 2326:
            raise ValueError("Parking layer must be EPSG:2326")
        values = arcpy.RasterToNumPyArray(raster, nodata_to_value=-9999)
        source_crs = arcpy.SpatialReference(2326)
        with arcpy.da.SearchCursor(parking, ["OID@", "SHAPE@XY"]) as rows:
            for oid, point in rows:
                if not point:
                    continue
                nearest, distance = snap(point)
                if distance > 100 or any(math.dist(point, s["xy"]) < 250 for s in stations):
                    continue
                projected = arcpy.PointGeometry(arcpy.Point(*point), source_crs).projectAs(raster_crs).firstPoint
                col = math.floor((projected.X - raster.extent.XMin) / raster.meanCellWidth)
                row = values.shape[0] - 1 - math.floor((projected.Y - raster.extent.YMin) / raster.meanCellHeight)
                if not (0 <= row < values.shape[0] and 0 <= col < values.shape[1]):
                    continue
                score = round(float(values[row, col]), 2)
                if score > 0 and (candidate is None or (score, -oid) > (candidate["score"], -candidate["parking_oid"])):
                    candidate = dict(id="PLAN-1", name="规划候选停车场", node=nearest, xy=[round(v, 2) for v in point],
                                     snap_m=distance, capacity=2, score=score, parking_oid=oid)

    xs, ys = zip(*(point for road in roads for point in road[4]))
    bounds = (min(xs), min(ys), max(xs), max(ys))
    data = dict(bounds=bounds, nodes=nodes, roads=roads, stations=stations, candidate=candidate)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    args.output.write_bytes(gzip.compress(serialized, compresslevel=6, mtime=0))
    print(f"{len(nodes)} nodes, {len(roads)} roads, {len(stations)} stations, candidate: {candidate!r}")


if __name__ == "__main__":
    main()
