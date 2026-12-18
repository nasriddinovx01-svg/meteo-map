"""Chegaralarni BIR MARTA yuklaydi va data/ papkaga saqlaydi.
Viloyat chegarasi = o'sha viloyatga tegishli TUMANLAR birlashmasi, shuning uchun
viloyatlar bir-birini "yeb qo'ymaydi" va tumanlar bilan to'liq mos tushadi.
Birlamchi manba: GADM 4.1 (viloyat->tuman ierarxiyasi tayyor). Zaxira: geoBoundaries."""
import io, json, os, re, zipfile, requests
from shapely.geometry import shape, mapping, Point
from shapely.ops import unary_union

GADM = "https://geodata.ucdavis.edu/gadm/gadm4.1/json/gadm41_UZB_2.json.zip"
GB = "https://www.geoboundaries.org/api/current/gbOpen/UZB/{}/"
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
PREFIX = [("kara", "Qoraqalpog'iston"), ("qara", "Qoraqalpog'iston"), ("kor", "Qoraqalpog'iston"),
          ("xor", "Xorazm"), ("khor", "Xorazm"), ("nav", "Navoiy"), ("bux", "Buxoro"), ("bukh", "Buxoro"),
          ("sam", "Samarqand"), ("qash", "Qashqadaryo"), ("kash", "Qashqadaryo"), ("sur", "Surxondaryo"),
          ("jiz", "Jizzax"), ("dzh", "Jizzax"), ("sir", "Sirdaryo"), ("syr", "Sirdaryo"),
          ("far", "Farg'ona"), ("fer", "Farg'ona"), ("and", "Andijon"), ("nam", "Namangan")]
CITY = {r[0]: Point(r[4], r[3]) for r in REF}


def rnd(c):
    if isinstance(c, (int, float)):
        return round(c, 4)
    return [rnd(x) for x in c]


def out_geom(g):
    m = mapping(g.simplify(SIMPLIFY, preserve_topology=True))
    return {"type": m["type"], "coordinates": rnd(m["coordinates"])}


def geom_of(f):
    g = shape(f["geometry"])
    return g if g.is_valid else g.buffer(0)


def key_of(n1):
    n = re.sub(r"[^a-z]", "", n1.lower())
    if n.startswith(("tash", "tosh")):
        return "Toshkent sh." if ("city" in n or "shah" in n) else "Toshkent v."
    for pre, k in PREFIX:
        if n.startswith(pre):
            return k
    return None


def from_gadm():
    r = requests.get(GADM, timeout=300)
    r.raise_for_status()
    z = zipfile.ZipFile(io.BytesIO(r.content))
    feats = json.loads(z.read([n for n in z.namelist() if n.endswith(".json")][0]))["features"]
    groups = {}
    for f in feats:
        p = f["properties"]
        gid = p.get("GID_1") or p["NAME_1"]
        groups.setdefault(gid, {"n1": p["NAME_1"], "items": []})["items"].append((geom_of(f), p["NAME_2"]))
    keyed = {}
    for gid, v in groups.items():
        k = key_of(v["n1"])
        if k is None:  # nomi tanilmasa - markaziga eng yaqin viloyat
            c = unary_union([g for g, _ in v["items"]]).representative_point()
            k = min(CITY, key=lambda x: CITY[x].distance(c))
        keyed.setdefault(k, []).append((gid, v))
    # ikkita guruh "Toshkent v." bo'lib qolsa, kichigi shahar
    if len(keyed.get("Toshkent v.", [])) == 2 and "Toshkent sh." not in keyed:
        a, b = sorted(keyed["Toshkent v."], key=lambda x: unary_union([g for g, _ in x[1]["items"]]).area)
        keyed["Toshkent sh."] = [a]; keyed["Toshkent v."] = [b]
    if len(keyed) != 14:
        raise ValueError("GADM'da viloyatlar soni 14 emas: %d" % len(keyed))
    return [(g, n, k) for k, lst in keyed.items() for _, v in lst for g, n in v["items"]]


def from_gb():
    def load(level):
        meta = requests.get(GB.format(level), timeout=60).json()
        if isinstance(meta, list):
            meta = meta[0]
        return requests.get(meta.get("gjDownloadURL") or meta["simplifiedGeometryGeoJSON"], timeout=300).json()["features"]
    a1 = [geom_of(f) for f in load("ADM1")]
    reg = {}
    for short, _, _, lat, lon in REF:
        p = Point(lon, lat)
        reg[short] = min(a1, key=lambda g: (g.distance(p), g.area))
    items = []
    for f in load("ADM2"):
        g = geom_of(f)
        k = max(reg, key=lambda r: g.intersection(reg[r]).area)
        if g.intersection(reg[k]).area == 0:
            c = g.representative_point(); k = min(reg, key=lambda r: reg[r].distance(c))
        items.append((g, f["properties"].get("shapeName", "").strip(), k))
    return items


try:
    items = from_gadm(); print("manba: GADM")
except Exception as e:
    print("GADM ishlamadi:", e, "-> geoBoundaries"); items = from_gb()

def fix_names(items):
    """Manbadagi ma'lum xato: Pastdarg'om va Payariq nomlari almashgan (Pastdarg'om janubda bo'lishi kerak)."""
    idx = {}
    for i, (g, n, k) in enumerate(items):
        t = re.sub(r"[^a-z]", "", n.lower())
        if k == "Samarqand" and t in ("pastdargom", "payariq"):
            idx[t] = i
    if len(idx) == 2:
        a, b = idx["pastdargom"], idx["payariq"]
        if items[a][0].centroid.y > items[b][0].centroid.y:
            (ga, na, ka), (gb, nb, kb) = items[a], items[b]
            items[a], items[b] = (ga, nb, ka), (gb, na, kb)
            print("Pastdarg'om/Payariq nomlari almashtirildi")


fix_names(items)
regions = []
for short, full, city, lat, lon in REF:
    gs = [g for g, _, k in items if k == short]
    if not gs:
        print("OGOHLANTIRISH: viloyat topilmadi:", short); continue
    u = unary_union(gs).buffer(0.002).buffer(-0.002)  # tumanlar orasidagi tor yoriqlarni yopish
    regions.append({"type": "Feature",
                    "properties": {"name": short, "full": full, "city": city, "lat": lat, "lon": lon},
                    "geometry": out_geom(u)})

districts = []
for g, name, k in items:
    rp = g.representative_point()
    for s in (" District", " Tumani", " tumani", " City", " Region"):
        name = name.replace(s, "")
    districts.append({"type": "Feature",
                      "properties": {"name": name.strip(), "region": k, "lat": round(rp.y, 4), "lon": round(rp.x, 4)},
                      "geometry": out_geom(g)})

os.makedirs("data", exist_ok=True)
for fn, feats in (("data/regions.json", regions), ("data/districts.json", districts)):
    with open(fn, "w", encoding="utf-8") as fh:
        json.dump({"type": "FeatureCollection", "features": feats}, fh, ensure_ascii=False, separators=(",", ":"))
open("data/geo_v3.txt", "w").write("ok")
print("viloyat:", len(regions), "tuman:", len(districts))
