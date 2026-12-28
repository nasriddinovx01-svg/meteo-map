"""Ko'p modelli (5 ta) 7 kunlik yog'in: Open-Meteo orqali, natija - modellar medianasi.
Open-Meteo uchun API kalit kerak emas.
Ixtiyoriy:
  OWM_KEY muhit o'zgaruvchisi - OpenWeather 5 kunlik prognozi (faqat tuman nuqtalari, to'liq kunlar)
  data/dem.json yoki dem.json - relyef korreksiyasi
  --agg median|mean|trimmed|max|min (yoki AGG muhit o'zgaruvchisi) - hisoblash turi
Natija:
  data/rain.json  - tuman markazlari (jadval, qidiruv, yorliqlar uchun)
  data/grid.json  - O'zbekiston bo'ylab muntazam to'r (GRID_STEP daraja), xarita silliq chizilishi uchun
"""
import argparse, json, math, os, statistics, sys, time, requests
from datetime import datetime, timedelta, timezone

URL = "https://api.open-meteo.com/v1/forecast"
# nomzodlar (tartib bilan); ishlaydigan dastlabki 5 tasi olinadi
CAND = [("ecmwf_ifs025", "ECMWF IFS"), ("ecmwf_aifs025_single", "ECMWF AIFS"),
        ("gfs_seamless", "GFS"), ("icon_seamless", "ICON"), ("gem_seamless", "GEM"),
        ("meteofrance_seamless", "ARPEGE"), ("ukmo_seamless", "UKMO")]
NEED = 5
GRID_STEP = 0.25      # to'r qadami, daraja (0.25 ~ 21x28 km). Kerak bo'lsa 0.3 yoki 0.35 qiling
GRID_PARTS = 3        # to'r nuqtalari shuncha qismga bo'linadi
GRID_WINDOW = 180     # to'r yig'ilishi uchun umumiy vaqt, soniya (3 daqiqa); GRID_PARTS ga teng bo'linadi (~60 s dan)
GRID_BATCH = 50       # qism ichida bitta so'rovdagi nuqtalar soni

WEIGHTS = {"ecmwf_ifs025": 2.0}   # qolganlari 1.0; wmean uchun
AGGS = {"wmean": statistics.fmean,   # vazni bilan, combine() ga qarang
        "median": statistics.median,
        "mean": statistics.fmean,
        "trimmed": lambda v: statistics.fmean(sorted(v)[1:-1] if len(v) >= 4 else v),  # chetki 2 qiymatsiz
        "max": max, "min": min}
ap = argparse.ArgumentParser()
ap.add_argument("--agg", choices=list(AGGS), default=os.getenv("AGG", "wmean"))
AGG = ap.parse_args().agg
if AGG not in AGGS:
    sys.exit("AGG noto'g'ri: " + AGG)

OWM_URL = "https://api.openweathermap.org/data/2.5/forecast"
OWM_KEY = os.getenv("OWM_KEY") or os.getenv("owm_key")

# relyef korreksiyasi: taxminiy (empirik) koeffitsiyentlar, stansiya ma'lumoti bilan sozlang
DEM_K = 0.10              # har 1000 m balandlik farqiga +10% yog'in
DEM_REF = 0.25            # solishtirma (o'rtacha) balandlik radiusi, daraja
DEM_MIN, DEM_MAX = 0.7, 1.4


def load_dem():
    """Qo'llanadigan shakllar:
      to'r:      {"lon0","lat0","step" (yoki "dlon","dlat"),"nx","ny","z":[...]}  qatorlar janubdan shimolga
      nuqtalar:  [[lon,lat,z], ...] yoki [{"lon","lat","z"/"elev"}, ...]"""
    path = next((x for x in ("data/dem.json", "dem.json") if os.path.exists(x)), None)
    if not path:
        print("dem.json yo'q: relyef korreksiyasi o'chirilgan")
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        if isinstance(d, dict):
            dx, dy = d.get("dlon", d.get("step")), d.get("dlat", d.get("step"))
            if len(d["z"]) != d["nx"] * d["ny"]:
                raise ValueError("z uzunligi nx*ny ga teng emas")
            rows = [(d["lon0"] + (k % d["nx"]) * dx, d["lat0"] + (k // d["nx"]) * dy, z)
                    for k, z in enumerate(d["z"])]
        else:
            rows = [(r["lon"], r["lat"], r.get("z", r.get("elev"))) if isinstance(r, dict) else r for r in d]
        cells = {}
        for x, y, z in rows:
            if z is not None and z > -500:          # -9999 kabi bo'sh qiymatlar tashlanadi
                cells.setdefault((math.floor(x / DEM_REF), math.floor(y / DEM_REF)), []).append((x, y, z))
        return cells or None
    except Exception as e:
        print("OGOHLANTIRISH: dem.json o'qilmadi:", e)
        return None


DEM = load_dem()


# shamolga bog'liq relyef: taxminiy qiymatlar, stansiya ma'lumoti bilan sozlang
UP_K = 0.20               # shamolga qaragan yonbag'ir: har 1000 m ko'tarilishga +20%
SH_K = 0.12               # to'siq ortida: har 1000 m (BARRIER_MIN dan ortig'i) uchun -12%
BARRIER_MIN = 500         # bundan past to'siq soya bermaydi, m
# soya faqat ko'rsatilgan shamolda ishlaydi, boshqa paytda k >= 1
# (lat, lon, radius daraja, yo'nalish dan, yo'nalish gacha, eng kam tezlik m/s)
LOCAL = [
    (39.40, 67.24, 0.10, 135, 225, 6),   # Urgut: janubiy shamol (taxmin, tekshiring)
    (39.60, 67.10, 0.10, 135, 225, 6),   # Toyloq: janubiy shamol (taxmin, tekshiring)
]
ADD_MAX = 5.0             # relyef bir kunda ko'pi bilan shuncha mm qo'shadi yoki ayiradi
WIND = {}                 # {(lat, lon): {sana: (shamol qayerdan, daraja; tezlik m/s)}}


def elev(lat, lon):
    """Eng yaqin DEM nuqtasi balandligi, yaqinda ma'lumot bo'lmasa None."""
    cx, cy = math.floor(lon / DEM_REF), math.floor(lat / DEM_REF)
    near = [p for a in (-1, 0, 1) for b in (-1, 0, 1) for p in DEM.get((cx + a, cy + b), [])]
    if not near:
        return None
    c = math.cos(math.radians(lat))
    x, y, z = min(near, key=lambda p: (p[1] - lat) ** 2 + ((p[0] - lon) * c) ** 2)
    return z if (y - lat) ** 2 + ((x - lon) * c) ** 2 <= 0.15 ** 2 else None


def load_wind():
    """700 hPa (~3 km) shamol, 1 darajali to'rda; yog'inli soatlarga ko'proq vazn."""
    pts = [(la, lo) for la in range(37, 47) for lo in range(56, 74)]
    for i in range(0, len(pts), 60):
        chunk = pts[i:i + 60]
        params = {"latitude": ",".join(str(p[0]) for p in chunk),
                  "longitude": ",".join(str(p[1]) for p in chunk),
                  "hourly": "wind_speed_700hPa,wind_direction_700hPa,precipitation",
                  "models": "gfs_seamless", "wind_speed_unit": "ms",
                  "forecast_days": 7, "timezone": "Asia/Tashkent"}
        try:
            r = requests.get(URL, params=params, timeout=120)
            r.raise_for_status()
            for p, loc in zip(chunk, r.json()):
                h, acc = loc["hourly"], {}
                for t, sp, d, pr in zip(h["time"], h["wind_speed_700hPa"],
                                        h["wind_direction_700hPa"], h["precipitation"]):
                    if sp is None or d is None:
                        continue
                    w = 0.05 + (pr or 0)
                    v = acc.setdefault(t[:10], [0, 0, 0])
                    v[0] += w * sp * math.sin(math.radians(d))
                    v[1] += w * sp * math.cos(math.radians(d))
                    v[2] += w
                WIND[p] = {day: (math.degrees(math.atan2(e, n)) % 360, math.hypot(e, n) / w)
                           for day, (e, n, w) in acc.items()}
        except Exception as e:
            print("OGOHLANTIRISH: shamol olinmadi:", e)
        time.sleep(3)


def relief(lat, lon, day):
    """Shu kungi shamolga qarab yog'in ko'paytuvchisi. Ma'lumot yetmasa 1.0."""
    if not DEM:
        return 1.0
    wind = WIND.get((round(lat), round(lon)), {}).get(day)
    here = elev(lat, lon)
    if not wind or here is None:
        return 1.0
    d, speed = wind
    c = math.cos(math.radians(lat))

    def at(km):           # km > 0: shamol kelayotgan tomon, km < 0: shamol ketayotgan tomon
        return elev(lat + km * math.cos(math.radians(d)) / 111,
                    lon + km * math.sin(math.radians(d)) / (111 * c))

    up = [z for z in map(at, (10, 20, 30)) if z is not None]
    far = [z for z in map(at, (10, 20, 30, 45, 60, 80)) if z is not None]
    down = [z for z in map(at, (-10, -20, -30)) if z is not None]
    rise = here - statistics.fmean(up) if up else 0           # yonbag'irda ko'tarilish
    ahead = statistics.fmean(down) - here if down else 0      # tog' oldi (etak)
    barrier = max(far) - here if far else 0                   # shamol tomondagi to'siq
    effect = (UP_K * max(0, rise, ahead) - SH_K * max(0, barrier - BARRIER_MIN)) / 1000
    k = min(DEM_MAX, max(DEM_MIN, 1 + effect * min(1, speed / 10)))
    for y, x, r, d1, d2, vmin in LOCAL:
        if (lat - y) ** 2 + ((lon - x) * c) ** 2 <= r ** 2:
            shadow = (d - d1) % 360 <= (d2 - d1) % 360 and speed >= vmin
            if not shadow:
                k = max(k, 1.0)
    return k


def save(path, obj):
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(obj, fh, separators=(",", ":"))
    os.replace(path + ".tmp", path)


def owm(p):
    """{sana: mm} - faqat 8 ta 3 soatlik qadami to'liq kunlar. Xato bo'lsa {}."""
    try:
        r = requests.get(OWM_URL, params={"lat": p["lat"], "lon": p["lon"], "appid": OWM_KEY,
                                          "units": "metric"}, timeout=30)
        if r.status_code != 200:
            print("OpenWeather xatosi: HTTP", r.status_code)
            return r.status_code
        acc = {}
        for x in r.json()["list"]:
            # dt - 3 soatlik oraliq oxiri; o'rtasi bo'yicha Toshkent sanasi (UTC+5)
            day = datetime.fromtimestamp(x["dt"] - 5400 + 18000, timezone.utc).date().isoformat()
            mm = x.get("rain", {}).get("3h", 0) + x.get("snow", {}).get("3h", 0)
            acc.setdefault(day, []).append(mm)
        return {d: sum(v) for d, v in acc.items() if len(v) == 8}
    except Exception as e:
        print("OpenWeather xatosi:", type(e).__name__)   # URL ichidagi kalit logga chiqmasin
        return {}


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


def combine(v, w):
    if AGG == "wmean":
        return sum(a * b for a, b in zip(v, w)) / sum(w)
    return AGGS[AGG](v)


def run(points, models, batch, pause, extra=None):
    """Har nuqta uchun 7 kunlik yig'indi va kunlik qiymatlar (AGG bo'yicha). Xato bo'lsa None."""
    mm, daily_mm, used, days = [], [], {m: 0 for m, _ in models}, None
    for i in range(0, len(points), batch):
        chunk = points[i:i + batch]
        data = call(chunk, [m for m, _ in models])
        if data is None or len(data) != len(chunk):
            return None
        for n, (p, loc) in enumerate(zip(chunk, data)):
            daily = loc["daily"]; days = days or daily["time"]
            sers, ws, totals, tw = [], [], [], []
            for m, _ in models:
                a = series(daily, m, False)
                if not a:
                    continue
                sers.append(a); ws.append(WEIGHTS.get(m, 1.0))
                if all(x is not None for x in a):
                    totals.append(sum(a)); tw.append(ws[-1]); used[m] += 1
            more = extra[i + n] if extra else {}
            row, base, adj = [], 0, 0
            for t, day in enumerate(daily["time"]):
                v = [a[t] for a in sers if a[t] is not None]
                w = [x for a, x in zip(sers, ws) if a[t] is not None]
                ok = len(v) >= 3              # OpenWeather yolg'iz o'zi yetarli emas
                if ok and day in more:
                    v.append(more[day]); w.append(1.0)
                if not ok:
                    row.append(None); continue
                b, k = combine(v, w), relief(p["lat"], p["lon"], day)
                a_day = b + max(-ADD_MAX, min(ADD_MAX, b * (k - 1)))
                base += b; adj += a_day
                row.append(round(a_day, 1))
            daily_mm.append(row)
            mm.append(round(combine(totals, tw) * (adj / base if base else 1), 1) if len(totals) >= 3 else None)
        time.sleep(pause)
    return mm, used, days, daily_mm


# 1) qaysi modellar ishlashini tekshiramiz
models = []
for m, name in CAND:
    d = call(P[:1], [m])
    if d:
        a = series(d[0]["daily"], m, True)
        if a and all(x is not None for x in a):
            models.append((m, name))
    time.sleep(0.2)
    if len(models) == NEED:
        break
print("ishlaydigan modellar:", [n for _, n in models])
if len(models) < 3:
    print("Kamida 3 ta model kerak."); sys.exit(1)

# 2) tuman markazlari -> data/rain.json
if DEM:
    load_wind()
extra, owm_ok = None, 0
if OWM_KEY:
    extra = []
    for p in P:
        v = owm(p)
        if v in (401, 429):                 # kalit xato yoki limit: davom etish befoyda
            break
        extra.append(v if isinstance(v, dict) else {})
        time.sleep(1.1)                     # bepul reja: daqiqasiga 60 so'rov
    extra += [{}] * (len(P) - len(extra))
    owm_ok = sum(bool(x) for x in extra)
    print(f"OpenWeather: {owm_ok}/{len(P)} nuqta")
res = run(P, models, 50, 3, extra)
if res is None:
    print("Ma'lumot to'liq emas, eski ma'lumot saqlanadi."); sys.exit(1)
mm, used, days, daily_mm = res
if sum(x is None for x in mm) > len(mm) * 0.2:
    print("Juda ko'p bo'sh nuqta, eski ma'lumot saqlanadi."); sys.exit(1)

names = [n for m, n in models if used[m] > len(P) * 0.5]
now = datetime.now(timezone.utc).isoformat()
out = {"updated": now, "models": names,
       "days": len(days), "start": days[0], "end": days[-1], "mm": mm,
       "agg": AGG, "dates": days, "daily": daily_mm, "relief": bool(DEM), "owm_points": owm_ok}
save("data/rain.json", out)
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
    gmm, gdaily, gdays = [], [], None
    size = math.ceil(len(pts) / GRID_PARTS)
    slot = GRID_WINDOW / GRID_PARTS          # har bir qism uchun ajratilgan vaqt oralig'i
    time.sleep(45)                            # tuman so'rovlaridan keyin daqiqalik limit tiklansin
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
        gmm += res[0]; gdaily += res[3]; gdays = gdays or res[2]
        print(f"to'r {q + 1}/{GRID_PARTS}-qism tayyor: {len(part)} nuqta")
    if sum(x is None for x in gmm) > len(gmm) * 0.2:
        raise RuntimeError("to'rda juda ko'p bo'sh nuqta")
    flat = [None] * (nx * ny)
    dflat = [[None] * (nx * ny) for _ in gdays]     # dflat[kun][katak]
    for (j, i), v, row in zip(want, gmm, gdaily):
        flat[j * nx + i] = v
        for t, x in enumerate(row):
            dflat[t][j * nx + i] = x
    gout = {"updated": now, "start": gdays[0], "end": gdays[-1], "step": s,
            "lon0": lon0, "lat0": lat0, "nx": nx, "ny": ny, "mm": flat,
            "agg": AGG, "dates": gdays, "daily": dflat, "relief": bool(DEM)}
    save("data/grid.json", gout)
    print("to'r tayyor:", len(pts), "nuqta")
except Exception as e:
    print("OGOHLANTIRISH: to'r yangilanmadi (eski grid.json qoladi):", e)
    sys.exit(2)
