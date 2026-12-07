#!/usr/bin/env python3
"""Tayyor PNG'lar: O'zbekiston va har bir viloyat (300 dpi, tuman markazlari qiymati bilan).

Kirish:  out/rain7d_latest.json, uz_regions.geojson, uz_districts.json
Chiqish: <papka>/uzbekiston.png, <papka>/<viloyat>.png, <papka>/index.json

    python make_pngs.py site/png
"""
import json
import re
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import PathPatch
from matplotlib.path import Path as MPath
from scipy.interpolate import RegularGridInterpolator

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "site/png")
OUT.mkdir(parents=True, exist_ok=True)

grid = json.load(open("out/rain7d_latest.json"))
regions = json.load(open("uz_regions.geojson", encoding="utf-8"))["features"]
districts = json.load(open("uz_districts.json", encoding="utf-8"))
interp = RegularGridInterpolator((grid["lats"], grid["lons"]), np.array(grid["fields"]["mean_w"]),
                                 method="linear", bounds_error=False, fill_value=np.nan)
for d in districts:
    d["v"] = float(interp([[d["lat"], d["lon"]]])[0])
districts = [d for d in districts if not np.isnan(d["v"])]
stamp = grid["updated"][:16].replace("T", " ")


def all_rings(g):
    polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
    return [np.array(r)[:, :2] for p in polys for r in p]


def draw(title, feats, ds, path, country):
    fig, ax = plt.subplots(figsize=(16, 10.5) if country else (10, 8.5))
    xs, ys = [], []
    for f in feats:
        rings = all_rings(f["geometry"])
        verts, codes = [], []
        for r in rings:
            verts += list(r) + [r[0]]
            codes += [MPath.MOVETO] + [MPath.LINETO] * (len(r) - 1) + [MPath.CLOSEPOLY]
            xs += list(r[:, 0]); ys += list(r[:, 1])
        ax.add_patch(PathPatch(MPath(verts, codes), fc="#eef2f6", ec="#7a8794", lw=0.9))
        if country:
            big = max(rings, key=len)
            ax.text((big[:, 0].min() + big[:, 0].max()) / 2, (big[:, 1].min() + big[:, 1].max()) / 2 + 0.25,
                    f["properties"]["name"], ha="center", fontsize=11, weight="bold", color="#28466e", alpha=.3)
    px, py = (max(xs) - min(xs)) * .03, (max(ys) - min(ys)) * .03
    ax.set_xlim(min(xs) - px, max(xs) + px); ax.set_ylim(min(ys) - py, max(ys) + py)
    ax.set_aspect(1 / np.cos(np.radians((min(ys) + max(ys)) / 2)))
    ax.axis("off")
    v = np.array([d["v"] for d in ds])
    sc = ax.scatter([d["lon"] for d in ds], [d["lat"] for d in ds], c=v, cmap="Blues",
                    vmin=v.min(), vmax=max(v.max(), v.min() + 1), s=40 if country else 90,
                    ec="#123", lw=.6, zorder=3)
    for d in ds:
        ax.annotate(f'{d["v"]:.0f}' if country else f'{d["v"]:.1f}', (d["lon"], d["lat"]),
                    xytext=(0, 5 if country else 7), textcoords="offset points", ha="center",
                    fontsize=6.5 if country else 9, weight="bold", zorder=4)
        if not country:
            ax.annotate(d["n"], (d["lon"], d["lat"]), xytext=(0, -12), textcoords="offset points",
                        ha="center", fontsize=7.5, color="#445", zorder=4)
    cb = fig.colorbar(sc, ax=ax, shrink=.5, pad=.01); cb.set_label("mm / 7 kun")
    fig.suptitle(title, x=.05, ha="left", fontsize=20, weight="bold")
    fig.text(.05, .93, f"7 kunlik yog'in yig'indisi, tuman markazlari · yangilangan: {stamp}", fontsize=10, color="#556")
    fig.text(.05, .02, "Open-Meteo + OpenWeather, interpolyatsiya · chegaralar: geoBoundaries", fontsize=7, color="#99a")
    fig.savefig(path, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)


index = {}
draw("O'zbekiston", regions, districts, OUT / "uzbekiston.png", True)
index["O'zbekiston"] = "png/uzbekiston.png"
for i, f in enumerate(regions):
    name = f["properties"]["name"]
    ds = [d for d in districts if d["r"] == name]
    if not ds:
        continue
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or f"viloyat{i}"
    draw(name, [f], ds, OUT / f"{slug}.png", False)
    index[name] = f"png/{slug}.png"
json.dump(index, open(OUT / "index.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(len(index), "ta PNG tayyor ->", OUT)
