"""Chegaralarni BIR MARTA yuklaydi va data/ papkaga saqlaydi.
Natija: data/regions.json (14 viloyat), data/districts.json (tumanlar)."""
import json, os, requests
from shapely.geometry import shape, mapping, Point

API = "https://www.geoboundaries.org/api/current/gbOpen/UZB/{}/"
SIMPLIFY = 0.003  # ~300 m

# (qisqa nom, to'liq nom, markaz shahar, lat, lon)
REF = [
    ("Qoraqalpog'iston", "Qoraqalpog'iston Respublikasi", "Nukus", 42.46, 59.61),
    ("Xorazm", "Xorazm viloyati", "Urganch", 41.55, 60.63),
    ("Navoiy", "Navoiy viloyati", "Navoiy", 40.10, 65.37),
    ("Buxoro", "Buxoro viloyati", "Buxoro", 39.77, 64.42),
    ("Samarqand", "Samarqand viloyati", "Samarqand", 39.65, 66.96),
    ("Qashqadaryo", "Qashqadaryo viloyati", "Qarshi", 38.86, 65.79),
    ("Surxondaryo", "Surxondaryo viloyati", "Termiz", 37.22, 67.28),
    ("Jizzax", "Jizzax viloyati", "Jizzax", 40.12, 67.84),
    ("Sirdaryo", "Sirdaryo viloyati", "Guliston", 40.49, 68.78),
    ("Toshkent v.", "Toshkent viloyati", "Nurafshon", 41.04, 69.36),
    ("Toshkent sh.", "Toshkent shahri", "Toshkent", 41.31, 69.28),
    ("Farg'ona", "Farg'ona viloyati", "Farg'ona", 40.38, 71.78),
    ("Andijon", "Andijon viloyati", "Andijon", 40.78, 72.34),
    ("Namangan", "Namangan viloyati", "Namangan", 41.00, 71.67),
]


def rnd(c):
    if isinstance(c, (int, float)):
        return round(c, 4)
    return [rnd(x) for x in c]


def load(level):
    meta = requests.get(API.format(level), timeout=60).json()
    if isinstance(meta, list):
        meta = meta[0]
    url = meta.get("gjDownloadURL") or meta["simplifiedGeometryGeoJSON"]
    print(level, url)
    return requests.get(url, timeout=300).json()["features"]


def geom_of(f):
    g = shape(f["geometry"])
    if not g.is_valid:
        g = g.buffer(0)
    return g


def out_geom(g):
    g = g.simplify(SIMPLIFY, preserve_topology=True)
    m = mapping(g)
    return {"type": m["type"], "coordinates": rnd(m["coordinates"])}


adm1 = [(geom_of(f), f) for f in load("ADM1")]
regions, taken = [], set()
for short, full, city, lat, lon in REF:
    p = Point(lon, lat)
    best = min(range(len(adm1)), key=lambda i: (adm1[i][0].distance(p), adm1[i][0].area))
    g = adm1[best][0]
    taken.add(best)
    regions.append({"type": "Feature",
                    "properties": {"name": short, "full": full, "city": city, "lat": lat, "lon": lon},
                    "geometry": out_geom(g), "_g": g})
if len(taken) != 14:
    print("OGOHLANTIRISH: viloyatlar soni 14 emas:", len(taken))

districts = []
for g, f in ((geom_of(f), f) for f in load("ADM2")):
    rp = g.representative_point()
    cands = [r for r in regions if r["_g"].contains(rp)]
    if not cands:
        cands = [min(regions, key=lambda r: r["_g"].distance(rp))]
    reg = min(cands, key=lambda r: r["_g"].area)
    name = f["properties"].get("shapeName", "").strip()
    for s in (" District", " Tumani", " tumani", " City", " Region"):
        name = name.replace(s, "")
    districts.append({"type": "Feature",
                      "properties": {"name": name, "region": reg["properties"]["name"],
                                     "lat": round(rp.y, 4), "lon": round(rp.x, 4)},
                      "geometry": out_geom(g)})

for r in regions:
    del r["_g"]
os.makedirs("data", exist_ok=True)
for fn, feats in (("data/regions.json", regions), ("data/districts.json", districts)):
    with open(fn, "w", encoding="utf-8") as fh:
        json.dump({"type": "FeatureCollection", "features": feats}, fh, ensure_ascii=False, separators=(",", ":"))
print("viloyat:", len(regions), "tuman:", len(districts))
