#!/usr/bin/env python3
"""O'zbekiston viloyat chegaralari va tuman markazlarini yuklab oladi (bir marta ishga tushiriladi).
Manba: geoBoundaries (gbOpen, ADM1 = viloyatlar, ADM2 = tumanlar). Tuman markazi = tuman chegarasining markazi.
Natija: uz_regions.geojson va uz_districts.json  (index.html bilan bir papkaga qo'ying)

    pip install requests
    python build_geodata.py
"""
import json
import math

import requests

API = "https://www.geoboundaries.org/api/current/gbOpen/UZB/{}/"


def load(level):
    meta = requests.get(API.format(level), timeout=60).json()
    return requests.get(meta["simplifiedGeometryGeoJSON"], timeout=180).json()


def outer_rings(g):
    polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
    return [[[p[0], p[1]] for p in poly[0]] for poly in polys]


def centroid(ring):
    a = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        f = x0 * y1 - x1 * y0
        a += f; cx += (x0 + x1) * f; cy += (y0 + y1) * f
    if abs(a) < 1e-12:
        return ring[0][0], ring[0][1], 0.0
    return cx / (3 * a), cy / (3 * a), abs(a) / 2


def inside(x, y, ring):
    c = False
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
            c = not c
    return c


def rnd(o):
    return [rnd(i) for i in o] if isinstance(o, list) else round(o, 3)


regs = load("ADM1")["features"]
feats, reg_rings = [], []
for f in regs:
    name = f["properties"]["shapeName"]
    g = f["geometry"]
    feats.append({"type": "Feature", "properties": {"name": name},
                  "geometry": {"type": g["type"], "coordinates": rnd(g["coordinates"])}})
    reg_rings.append((name, outer_rings(g)))
with open("uz_regions.geojson", "w", encoding="utf-8") as fh:
    json.dump({"type": "FeatureCollection", "features": feats}, fh, separators=(",", ":"), ensure_ascii=False)

out = []
for f in load("ADM2")["features"]:
    lon, lat, _ = max((centroid(r) for r in outer_rings(f["geometry"])), key=lambda t: t[2])
    reg = next((n for n, rr in reg_rings if any(inside(lon, lat, r) for r in rr)), None)
    if reg is None:   # chegara chetida tushsa: eng yaqin viloyat
        reg = min(reg_rings, key=lambda t: min(math.hypot(lon - p[0], lat - p[1])
                                                for r in t[1] for p in r))[0]
    out.append({"n": f["properties"]["shapeName"], "r": reg, "lat": round(lat, 3), "lon": round(lon, 3)})
with open("uz_districts.json", "w", encoding="utf-8") as fh:
    json.dump(out, fh, separators=(",", ":"), ensure_ascii=False)

print(f"{len(feats)} viloyat, {len(out)} tuman saqlandi")
