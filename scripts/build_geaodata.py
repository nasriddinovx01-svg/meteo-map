#!/usr/bin/env python3
"""Viloyat chegaralari (uz_regions.geojson) va tuman markazlari (uz_districts.json) ni
geoBoundaries (gbOpen) dan yaratadi. Faqat standart kutubxona kerak.

Natija fayllari repo ILDIZIGA yoziladi (index.html yoniga): skript scripts/ ichida tursa ham.
"""
import json, sys, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if ROOT.name == "scripts":
    ROOT = ROOT.parent

API = "https://www.geoboundaries.org/api/current/gbOpen/UZB/{lvl}/"

# Viloyat nomi -> markazi (lon, lat). Poligonlar shu nuqta orqali nomlanadi,
# shunda nomlar index.html dagi bilan doim bir xil bo'ladi.
ANCHORS = {
    "Andijon viloyati": (72.34, 40.78),
    "Buxoro viloyati": (64.43, 39.77),
    "Farg'ona viloyati": (71.78, 40.38),
    "Jizzax viloyati": (67.84, 40.12),
    "Xorazm viloyati": (60.63, 41.55),
    "Namangan viloyati": (71.67, 41.00),
    "Navoiy viloyati": (65.37, 40.10),
    "Qashqadaryo viloyati": (65.79, 38.86),
    "Qoraqalpog'iston Respublikasi": (59.61, 42.46),
    "Samarqand viloyati": (66.96, 39.65),
    "Sirdaryo viloyati": (68.78, 40.49),
    "Surxondaryo viloyati": (67.28, 37.22),
    "Toshkent viloyati": (69.36, 41.04),
    "Toshkent shahri": (69.28, 41.31),
}


def get_json(url, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "meteo-map/1.0"})
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.load(r)
        except Exception as e:
            print(f"  urinish {i + 1}/{tries} xato: {e}", file=sys.stderr)
            time.sleep(4 * (i + 1))
    raise RuntimeError("yuklab bo'lmadi: " + url)


def fetch_level(lvl):
    meta = get_json(API.format(lvl=lvl))
    if isinstance(meta, list):
        meta = meta[0]
    url = meta.get("simplifiedGeometryGeoJSON") or meta["gjDownloadURL"]
    print(f"{lvl}: {url}")
    return get_json(url)


def polys(geom):
    if geom["type"] == "Polygon":
        return [geom["coordinates"]]
    if geom["type"] == "MultiPolygon":
        return geom["coordinates"]
    return []


def in_ring(x, y, ring):
    ins = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            ins = not ins
        j = i
    return ins


def in_poly(x, y, poly):
    return in_ring(x, y, poly[0]) and not any(in_ring(x, y, h) for h in poly[1:])


def in_geom(x, y, geom):
    return any(in_poly(x, y, p) for p in polys(geom))


def ring_centroid(ring):
    a = cx = cy = 0.0
    for i in range(len(ring) - 1):
        x0, y0, x1, y1 = ring[i][0], ring[i][1], ring[i + 1][0], ring[i + 1][1]
        c = x0 * y1 - x1 * y0
        a += c
        cx += (x0 + x1) * c
        cy += (y0 + y1) * c
    if abs(a)
