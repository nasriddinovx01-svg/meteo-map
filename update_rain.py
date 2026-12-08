"""Ko'p modelli (5 ta) 7 kunlik yog'in: Open-Meteo orqali, natija - modellar medianasi.
API kalit KERAK EMAS.
Natija:
  data/rain.json  - tuman markazlari (jadval, qidiruv, yorliqlar uchun)
  data/grid.json  - O'zbekiston bo'ylab muntazam to'r (GRID_STEP daraja), xarita silliq chizilishi uchun
"""
import json, math, statistics, sys, time, requests
from datetime import datetime, timezone

URL = "https://api.open-meteo.com/v1/forecast"
# nomzodlar (tartib bilan); ishlaydigan dastlabki 5 tasi olinadi
CAND = [("ecmwf_ifs025", "ECMWF IFS"), ("ecmwf_aifs025_single", "ECMWF AIFS"),
        ("gfs_seamless", "GFS"), ("icon_seamless", "ICON"), ("gem_seamless", "GEM"),
        ("meteofrance_seamless", "ARPEGE"), ("ukmo_seamless", "UKMO")]
NEED = 5
GRID_STEP = 0.25      # to'r qadami, daraja (0.25 ~ 21x28 km). Kerak bo'lsa 0.3 yoki 0.35 qiling
GRID_PARTS = 3        # to'r nuqtalari shuncha qismga bo'linadi
GRID_WINDOW = 240     # to'r yig'ilishi uchun umumiy vaqt, soniya (4 daqiqa); GRID_PARTS ga teng bo'linadi (~80 s dan)
GRID_BATCH = 50       # qism ichida bitta so'rovdagi nuqtalar soni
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


def run(points, models, batch, pause):
    """Har nuqta uchun modellar 7 kunlik yig'indisining medianasi. Xato bo'lsa None qaytaradi."""
    mm, used, days = [], {m: 0 for m, _ in models}, None
    for i in range(0, len(points), batch):
        chunk = points[i:i + batch]
        data = call(chunk, [m for m, _ in models])
        if data is None or len(data) != len(chunk):
            return None
        for loc in data:
            daily = loc["daily"]; days = days or daily["time"]
            vals = []
            for m, _ in models:
                a = series(daily, m, False)
                if a and all(x is not None for x in a):
                    vals.append(sum(a)); used[m] += 1
            mm.append(round(statistics.median(vals), 1) if len(vals) >= 3 else None)
        time.sleep(pause)
    return mm, used, days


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

# 2) tuman markazlari -> data/rain.json
res = run(P, models, 50, 3)
if res is None:
    print("Ma'lumot to'liq emas, eski ma'lumot saqlanadi."); sys.exit(1)
mm, used, days = res
if sum(x is None for x in mm) > len(mm) * 0.2:
    print("Juda ko'p bo'sh nuqta, eski ma'lumot saqlanadi."); sys.exit(1)

names = [n for m, n in models if used[m] > len(P) * 0.5]
now = datetime.now(timezone.utc).isoformat()
out = {"updated": now, "models": names,
       "days": len(days), "start": days[0], "end": days[-1], "mm": mm}
with open("data/rain.json", "w", encoding="utf-8") as fh:
    json.dump(out, fh, separators=(",", ":"))
print("tayyor:", out["start"], out["end"], names)


# 3) muntazam to'r -> data/grid.json (xato bo'lsa faqat ogohlantiradi, rain.json saqlanib qoladi)
def ring_has(r, x, y):
    ins = False
    j = len(r) - 1
    for i in range(len(r)):
        xi, yi, xj, yj = r[i][0], r[i][1], r[j][0], r[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            ins = not ins
        j = i
    return ins


def inside(polys, x, y):
    for poly in polys:            # har bir poligon: even-odd barcha halqalar bo'yicha
        if sum(ring_has(r, x, y) for r in poly) % 2:
            return True
    return False


try:
    regs = json.load(open("data/regions.json", encoding="utf-8"))["features"]
    polys = []
    for f in regs:
        g = f["geometry"]
        polys += [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
    xs = [c[0] for p in polys for r in p for c in r]
    ys = [c[1] for p in polys for r in p for c in r]
    s = GRID_STEP
    lon0, lat0 = math.floor(min(xs) / s) * s, math.floor(min(ys) / s) * s
    nx = math.ceil((max(xs) - lon0) / s) + 1
    ny = math.ceil((max(ys) - lat0) / s) + 1
    ins = [[inside(polys, lon0 + i * s, lat0 + j * s) for i in range(nx)] for j in range(ny)]
    want = []                      # chegara ichidagi + 1 katak bufer (chekka silliq chiqishi uchun)
    for j in range(ny):
        for i in range(nx):
            if any(ins[b][a] for b in range(max(0, j - 1), min(ny, j + 2))
                   for a in range(max(0, i - 1), min(nx, i + 2))):
                want.append((j, i))
    pts = [{"lat": round(lat0 + j * s, 4), "lon": round(lon0 + i * s, 4)} for j, i in want]
    print("to'r nuqtalari:", len(pts), f"({nx}x{ny}, qadam {s}°)")
    gmm, gdays = [], None
    size = math.ceil(len(pts) / GRID_PARTS)
    slot = GRID_WINDOW / GRID_PARTS          # har bir qism uchun ajratilgan vaqt oralig'i
    t0 = time.monotonic()
    for q in range(GRID_PARTS):
        part = pts[q * size:(q + 1) * size]
        if not part:
            break
        wait = t0 + q * slot - time.monotonic()  # qism o'z oralig'i boshlanishini kutadi
        if wait > 0:
            print(f"{wait:.0f} s kutamiz (limit uchun)...")
            time.sleep(wait)
        res = run(part, models, GRID_BATCH, 2)
        if res is None:
            raise RuntimeError(f"to'r {q + 1}-qismi to'liq emas")
        gmm += res[0]; gdays = gdays or res[2]
        print(f"to'r {q + 1}/{GRID_PARTS}-qism tayyor: {len(part)} nuqta")
    if sum(x is None for x in gmm) > len(gmm) * 0.2:
        raise RuntimeError("to'rda juda ko'p bo'sh nuqta")
    flat = [None] * (nx * ny)
    for (j, i), v in zip(want, gmm):
        flat[j * nx + i] = v
    gout = {"updated": now, "start": gdays[0], "end": gdays[-1], "step": s,
            "lon0": lon0, "lat0": lat0, "nx": nx, "ny": ny, "mm": flat}
    with open("data/grid.json", "w", encoding="utf-8") as fh:
        json.dump(gout, fh, separators=(",", ":"))
    print("to'r tayyor:", len(pts), "nuqta")
except Exception as e:
    print("OGOHLANTIRISH: to'r yangilanmadi (xarita tuman nuqtalaridan chiziladi):", e)
