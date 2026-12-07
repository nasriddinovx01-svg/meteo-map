"""Ko'p modelli (5 ta) 7 kunlik yog'in: Open-Meteo orqali, natija - modellar medianasi.
API kalit KERAK EMAS. Natija: data/rain.json (eskisi o'rniga yoziladi)."""
import json, statistics, sys, time, requests
from datetime import datetime, timezone

URL = "https://api.open-meteo.com/v1/forecast"
# nomzodlar (tartib bilan); ishlaydigan dastlabki 5 tasi olinadi
CAND = [("ecmwf_ifs025", "ECMWF IFS"), ("ecmwf_aifs025_single", "ECMWF AIFS"),
        ("gfs_seamless", "GFS"), ("icon_seamless", "ICON"), ("gem_seamless", "GEM"),
        ("meteofrance_seamless", "ARPEGE"), ("ukmo_seamless", "UKMO")]
NEED = 5
feats = json.load(open("data/districts.json", encoding="utf-8"))["features"]
P = [f["properties"] for f in feats]


def call(pts, models):
    params = {"latitude": ",".join(str(p["lat"]) for p in pts),
              "longitude": ",".join(str(p["lon"]) for p in pts),
              "daily": "precipitation_sum", "models": ",".join(models),
              "forecast_days": 7, "timezone": "Asia/Tashkent"}
    for k in range(4):
        try:
            r = requests.get(URL, params=params, timeout=120)
            r.raise_for_status()
            d = r.json()
            return d if isinstance(d, list) else [d]
        except Exception as e:
            print("so'rov xatosi:", e)
            time.sleep(10 * (k + 1))
    return None


def series(daily, m, single):
    return daily.get("precipitation_sum_" + m) or (daily.get("precipitation_sum") if single else None)


# 1) qaysi modellar ishlashini tekshiramiz
models = []
for m, name in CAND:
    d = call(P[:1], [m])
    if d:
        a = series(d[0]["daily"], m, True)
        if a and all(x is not None for x in a):
            models.append((m, name))
    time.sleep(1)
    if len(models) == NEED:
        break
print("ishlaydigan modellar:", [n for _, n in models])
if len(models) < 3:
    print("Kamida 3 ta model kerak."); sys.exit(1)

# 2) barcha nuqtalar (bo'lib-bo'lib), har nuqta uchun 7 kunlik yig'indi medianasi
mm, used, days = [], {m: 0 for m, _ in models}, None
for i in range(0, len(P), 50):
    data = call(P[i:i + 50], [m for m, _ in models])
    if data is None or len(data) != len(P[i:i + 50]):
        print("Ma'lumot to'liq emas, eski ma'lumot saqlanadi."); sys.exit(1)
    for loc in data:
        daily = loc["daily"]; days = days or daily["time"]
        vals = []
        for m, _ in models:
            a = series(daily, m, False)
            if a and all(x is not None for x in a):
                vals.append(sum(a)); used[m] += 1
        mm.append(round(statistics.median(vals), 1) if len(vals) >= 3 else None)
    time.sleep(3)

if sum(x is None for x in mm) > len(mm) * 0.2:
    print("Juda ko'p bo'sh nuqta, eski ma'lumot saqlanadi."); sys.exit(1)

names = [n for m, n in models if used[m] > len(P) * 0.5]
out = {"updated": datetime.now(timezone.utc).isoformat(), "models": names,
       "days": len(days), "start": days[0], "end": days[-1], "mm": mm}
with open("data/rain.json", "w", encoding="utf-8") as fh:
    json.dump(out, fh, separators=(",", ":"))
print("tayyor:", out["start"], out["end"], names)
