#!/usr/bin/env python3
"""7 kunlik yog'in yig'indisi: multimodel + katak interpolyatsiyasi.

Ishlatish:
    export OWM_API_KEY="kalitingiz"
    pip install requests pyyaml numpy scipy matplotlib
    python multimodel_rain.py config.yml            # bir marta yangilash
    python multimodel_rain.py config.yml --daemon   # jadval bo'yicha (06:00, 19:00)
"""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
import shutil
import subprocess
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path

import numpy as np
import requests
import yaml
from scipy.interpolate import RegularGridInterpolator

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
CFG_PATH = ARGS[0] if ARGS else "config.yml"
cfg = yaml.safe_load(open(CFG_PATH))
DAYS = cfg["forecast_days"]
TZ = ZoneInfo(cfg["schedule"]["timezone"])
TIMES = sorted(cfg["schedule"]["times"])          # masalan ["06:00", "19:00"]


def next_run(now):
    for t in TIMES:
        h, m = map(int, t.split(":"))
        c = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if c > now:
            return c
    h, m = map(int, TIMES[0].split(":"))
    return (now + timedelta(days=1)).replace(hour=h, minute=m, second=0, microsecond=0)


if "--daemon" in sys.argv:                          # jadval rejimi
    while True:
        now = datetime.now(TZ)
        nxt = next_run(now)
        print(f"Keyingi yangilanish: {nxt:%Y-%m-%d %H:%M}", flush=True)
        time.sleep(max(0, (nxt - now).total_seconds()))
        subprocess.run([sys.executable, __file__, CFG_PATH])   # xato bo'lsa ham davom etadi

OUT = Path(cfg["output"]["dir"]); OUT.mkdir(exist_ok=True)
CACHE = Path(cfg["output"]["cache_dir"]); CACHE.mkdir(exist_ok=True)
NOW = datetime.now(TZ)
_past = [t for t in TIMES if t <= NOW.strftime("%H:%M")]
RUN_ID = f"{NOW:%Y-%m-%d}_{(_past[-1] if _past else TIMES[-1]).replace(':', '')}"

# eski kesh fayllarini tozalash
_old = time.time() - cfg["output"].get("cache_keep_days", 3) * 86400
for _f in CACHE.glob("owm_*.json"):
    if _f.stat().st_mtime < _old:
        _f.unlink()


def http_get(url, **kw):
    """Qayta urinish bilan GET (nazoratsiz ishga tushirish uchun)."""
    for i in range(3):
        try:
            r = requests.get(url, **kw)
            r.raise_for_status()
            return r
        except requests.RequestException:
            if i == 2:
                raise
            time.sleep(5 * (i + 1))


def axis(a, b, step):
    return np.linspace(a, b, int(round((b - a) / step)) + 1)


# ---------- 1. Seyrak katak ----------
r = cfg["region"]
lats = axis(r["south"], r["north"], cfg["grid"]["coarse_step_deg"])
lons = axis(r["west"], r["east"], cfg["grid"]["coarse_step_deg"])
pts = [(la, lo) for la in lats for lo in lons]
print(f"Seyrak katak: {len(lats)}x{len(lons)} = {len(pts)} nuqta")


# ---------- 2. OpenWeather (nuqta uchun 1 so'rov) ----------
def owm_point(p):
    la, lo = p
    f = CACHE / f"owm_{RUN_ID}_{la:.3f}_{lo:.3f}.json"
    if f.exists():
        return json.loads(f.read_text())
    c = cfg["openweather"]
    resp = http_get(c["url"], params=dict(
        lat=la, lon=lo, units="metric", appid=os.environ[c["api_key_env"]],
        exclude="current,minutely,hourly,alerts"), timeout=30)
    resp.raise_for_status()
    total = 0.0
    for d in resp.json()["daily"][:DAYS]:
        total += d.get("rain", 0) or 0
        if c.get("include_snow"):
            total += d.get("snow", 0) or 0
    f.write_text(json.dumps(total))
    return total


def fetch_owm():
    c = cfg["openweather"]
    daily_use = len(pts) * len(TIMES)
    if daily_use > c["max_requests"]:
        sys.exit(f"Kuniga {daily_use} so'rov ({len(pts)} nuqta x {len(TIMES)} yangilanish) "
                 f"limitdan ({c['max_requests']}) ko'p. coarse_step_deg ni oshiring.")
    if c["api_key_env"] not in os.environ:
        sys.exit(f"{c['api_key_env']} o'rnatilmagan.")
    with ThreadPoolExecutor(c["workers"]) as ex:
        return np.array(list(ex.map(owm_point, pts)), dtype=float)


# ---------- 3. Open-Meteo (ko'p nuqta bitta so'rovda) ----------
def fetch_open_meteo(models):
    c = cfg["open_meteo"]
    out = {m: np.zeros(len(pts)) for m in models}
    n = c["chunk_size"]
    for i in range(0, len(pts), n):
        chunk = pts[i:i + n]
        resp = http_get(c["url"], params=dict(
            latitude=",".join(f"{a:.4f}" for a, _ in chunk),
            longitude=",".join(f"{b:.4f}" for _, b in chunk),
            daily="precipitation_sum", models=",".join(models),
            forecast_days=DAYS, timezone="UTC"), timeout=90)
        resp.raise_for_status()
        js = resp.json()
        js = js if isinstance(js, list) else [js]
        for j, d in enumerate(js):
            for m in models:
                key = f"precipitation_sum_{m}"
                vals = d["daily"].get(key, d["daily"].get("precipitation_sum"))
                out[m][i + j] = sum(v or 0 for v in vals[:DAYS])
        print(f"  Open-Meteo: {min(i + n, len(pts))}/{len(pts)}")
    return out


# ---------- 4. Yig'ish ----------
weights = cfg["models"]
om_models = [m for m in weights if m != "openweather"]
data = {}
if cfg["open_meteo"]["enabled"]:
    data.update(fetch_open_meteo(om_models))
if cfg["openweather"]["enabled"] and "openweather" in weights:
    try:
        data["openweather"] = fetch_owm()
    except Exception as e:
        print("OpenWeather o'tkazib yuborildi:", e)

names = list(data)
A = np.vstack([data[m] for m in names])                  # (modellar, nuqtalar)
w = np.array([weights[m] for m in names], dtype=float); w /= w.sum()
fields = {
    "mean_w": (w[:, None] * A).sum(0),
    "median": np.median(A, axis=0),
    "min": A.min(0),
    "max": A.max(0),
}
fields["spread"] = fields["max"] - fields["min"]
for m in names:
    fields[m] = data[m]


# ---------- 5. Interpolyatsiya ----------
g = cfg["grid"]
flat = axis(r["south"], r["north"], g["fine_step_deg"])
flon = axis(r["west"], r["east"], g["fine_step_deg"])
LA, LO = np.meshgrid(flat, flon, indexing="ij")
query = np.stack([LA.ravel(), LO.ravel()], axis=-1)

fine = {}
for k, v in fields.items():
    grid = v.reshape(len(lats), len(lons))
    f = RegularGridInterpolator((lats, lons), grid, method=g["interpolation"])
    z = f(query).reshape(LA.shape)
    fine[k] = np.clip(z, 0, None) if g.get("clip_negative", True) else z


# ---------- 6. Natija ----------
o = cfg["output"]
if o.get("csv"):
    cols = ["mean_w", "median", "min", "max", "spread"] + names
    arr = np.column_stack([LA.ravel(), LO.ravel()] + [fine[c].ravel() for c in cols])
    np.savetxt(OUT / f"rain7d_{RUN_ID}.csv", arr, delimiter=",",
               header="lat,lon," + ",".join(cols), comments="", fmt="%.3f")
if o.get("png"):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(1, 2, figsize=(16, 6.5))
    for a, key, title in zip(ax, ["mean_w", "spread"],
                             ["Vaznli o'rtacha, mm", "Modellar farqi (max-min), mm"]):
        im = a.pcolormesh(flon, flat, fine[key], shading="auto", cmap="YlGnBu" if key == "mean_w" else "OrRd")
        a.set_title(f"{title} ({DAYS} kun)"); plt.colorbar(im, ax=a)
    fig.savefig(OUT / f"rain7d_{RUN_ID}.png", dpi=300, bbox_inches="tight")
for ext in ("csv", "png"):                      # doim eng so'nggi nusxa
    src = OUT / f"rain7d_{RUN_ID}.{ext}"
    if src.exists():
        shutil.copy(src, OUT / f"rain7d_latest.{ext}")

# veb-sahifa (index.html) uchun seyrak katak JSON
json.dump({"updated": NOW.isoformat(), "days": DAYS, "lats": lats.tolist(), "lons": lons.tolist(),
           "fields": {k: np.round(v.reshape(len(lats), len(lons)), 2).tolist() for k, v in fields.items()}},
          open(OUT / "rain7d_latest.json", "w"))

print("Modellar:", names)
print(f"Hudud o'rtachasi: {fine['mean_w'].mean():.1f} mm, "
      f"maks: {fine['mean_w'].max():.1f} mm")
print("Saqlandi:", OUT.resolve())
