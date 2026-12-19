#!/usr/bin/env python3
"""Stiahne mesto z Overpassu a rozdeli ho na male dlazdice (data/<id>/<tx>_<ty>.json).
Pouzitie: python tools/build_city.py <id>            (stiahne z Overpassu)
          python tools/build_city.py <id> --input subor.json   (spracuje hotovy export, na testovanie)"""
import json, os, sys, math, time, shutil, re, datetime, urllib.request, urllib.parse
TW, TH = 0.015, 0.01
EXCLUDE = {"john a. costelloe", "hermann get", "dublin writers museum", "blackrock baths (closed)", "kilmainham jail museum"}
UA = "celiac-map-personal/1.0 (+https://github.com/dev-selmer/Celiac)"
EP = ["https://overpass.openstreetmap.fr/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
      "https://overpass-api.de/api/interpreter"]
PREF = [0]
CLS = {"motorway": 0, "trunk": 0, "primary": 0, "secondary": 0, "tertiary": 1}
ROADS = "motorway|trunk|primary|secondary|tertiary|unclassified|residential|living_street|pedestrian"

def tk(p): return (math.floor(p[1] / TW), math.floor(p[0] / TH))
def key(t): return "%d_%d" % t

def dp(pts, eps):
    if len(pts) < 3: return pts
    keep = [False] * len(pts); keep[0] = keep[-1] = True; st = [(0, len(pts) - 1)]
    while st:
        a, b = st.pop(); (y1, x1), (y2, x2) = pts[a], pts[b]
        dx, dy = x2 - x1, y2 - y1; n = dx * dx + dy * dy; md = -1; mi = -1
        for i in range(a + 1, b):
            y, x = pts[i]
            if n == 0: d = math.hypot(x - x1, y - y1)
            else:
                t = max(0, min(1, ((x - x1) * dx + (y - y1) * dy) / n))
                d = math.hypot(x - (x1 + t * dx), y - (y1 + t * dy))
            if d > md: md = d; mi = i
        if md > eps: keep[mi] = True; st.append((a, mi)); st.append((mi, b))
    return [p for p, k in zip(pts, keep) if k]

def geom(e): return [(round(g["lat"], 5), round(g["lon"], 5)) for g in e.get("geometry", [])]

class Out:
    def __init__(self): self.t = {}; self.sg = set(); self.sp = set(); self.names = set()
    def tile(self, k):
        return self.t.setdefault(k, {"r": [], "rc": [], "rn": [], "b": [], "pk": [], "wt": [], "wl": [], "p": []})
    def line(self, pts, cls, name):
        pts = dp(pts, 0.00002)
        if len(pts) < 2: return
        cur = [pts[0]]; ck = tk(pts[0]); res = []
        for j in range(1, len(pts)):
            p = pts[j]; k = tk(p)
            if k == ck: cur.append(p)
            else:
                cur.append(p); res.append((ck, cur)); cur = [pts[j - 1], p]; ck = k
        res.append((ck, cur))
        for k, c in res:
            if len(c) < 2: continue
            t = self.tile(key(k)); t["r"].append([list(x) for x in c]); t["rc"].append(cls); t["rn"].append(name)
    def poly(self, pts, layer, eps):
        pts = dp(pts, eps)
        if len(pts) < 4: return
        la = [p[0] for p in pts]; lo = [p[1] for p in pts]
        if layer == "b":
            if (max(lo) - min(lo)) * math.cos(math.radians(la[0])) * (max(la) - min(la)) * 111000 ** 2 < 12: return
        a = tk((min(la), min(lo))); b = tk((max(la), max(lo)))
        if a == b or layer == "b":
            ks = [tk(((sum(la) / len(la)), (sum(lo) / len(lo))))]
        else:
            ks = [(x, y) for x in range(a[0], b[0] + 1) for y in range(a[1], b[1] + 1)][:60]
        for k in ks: self.tile(key(k))[layer].append([list(x) for x in pts])

def stitch(segs):
    segs = [s for s in segs if len(s) > 1]; rings = []
    while segs:
        ring = segs.pop()
        changed = True
        while changed and ring[0] != ring[-1]:
            changed = False
            for i, s in enumerate(segs):
                if s[0] == ring[-1]: ring += s[1:]
                elif s[-1] == ring[-1]: ring += s[::-1][1:]
                elif s[-1] == ring[0]: ring = s[:-1] + ring
                elif s[0] == ring[0]: ring = s[::-1][:-1] + ring
                else: continue
                segs.pop(i); changed = True; break
        if ring[0] == ring[-1] and len(ring) > 3: rings.append(ring)
    return rings

def food_cat(t):
    a = t.get("amenity"); s = t.get("shop")
    m = {"restaurant": "restaurant", "cafe": "cafe", "fast_food": "fastfood", "bar": "bar", "pub": "pub",
         "biergarten": "pub", "ice_cream": "icecream"}
    if a in m: return m[a]
    if s == "bakery": return "bakery"
    if s in ("pastry", "confectionery"): return "cake"
    if s: return "shop"
    return "restaurant"

GFRX = re.compile(r"gluten|glut[eé]n|coeliac|celiac|bezlep|bezgluten", re.I)
FOODA = ("restaurant", "cafe", "fast_food", "bar", "pub", "ice_cream", "biergarten", "food_court")

def poiq(b):
    cl = ['nwr["diet:gluten_free"~"^(only|yes|limited)$"]({b});',
          'nwr["name"~"gluten|glutén|coeliac|celiac|bezlep|bezgluten",i]["amenity"~"^(restaurant|cafe|fast_food|bar|pub|ice_cream|food_court)$"]({b});',
          'nwr["name"~"gluten|glutén|coeliac|celiac|bezlep|bezgluten",i]["shop"~"^(bakery|pastry|confectionery|deli|health_food|supermarket|convenience)$"]({b});',
          'nwr["cuisine"~"gluten"]({b});',
          'nwr["tourism"~"^(attraction|museum|gallery|viewpoint|zoo|theme_park|aquarium)$"]({b});',
          'nwr["historic"~"^(castle|fort|manor|monument|ruins|archaeological_site|church)$"]["wikipedia"]({b});',
          'nwr["amenity"~"^(place_of_worship|theatre|arts_centre)$"]["wikipedia"]({b});',
          'nwr["leisure"~"^(park|garden|nature_reserve)$"]["wikipedia"]({b});',
          'nwr["natural"~"^(peak|beach|cave_entrance)$"]["name"]({b});']
    return "(" + "".join(cl).format(b=b) + ");out center tags;"

def poi(e, out, force=None):
    t = e.get("tags", {}); nm = t.get("name")
    if not nm: return
    if nm.lower() in EXCLUDE: return
    la = e.get("lat", (e.get("center") or {}).get("lat")); lo = e.get("lon", (e.get("center") or {}).get("lon"))
    if la is None: return
    wp = t.get("wikipedia", ""); wp = wp if re.match(r"^[a-z]{2,3}:", wp) else ""
    ad = (t.get("addr:street", "") + " " + t.get("addr:housenumber", "")).strip()
    def url(v):
        v = (v or "").strip()
        if v and not v.startswith("http"): v = "https://" + v
        return v if re.match(r"^https?://[^\s]+$", v) else ""
    web = url(t.get("website") or t.get("contact:website") or t.get("url"))
    menu = url(t.get("website:menu") or t.get("menu:url") or t.get("contact:menu"))
    g = t.get("diet:gluten_free")
    foodish = t.get("amenity") in FOODA or bool(t.get("shop"))
    namegf = foodish and (bool(GFRX.search(nm)) or "gluten" in (t.get("cuisine") or ""))
    if force or g in ("only", "yes", "limited") or namegf:
        cat = food_cat(t)
        tier = (force or {}).get("t") or ("b" if cat == "shop" else ("g" if g == "only" else "s"))
        if tier == "b" and cat != "shop": tier = "s"
        p = {"n": nm, "t": tier, "cat": cat, "la": round(la, 6), "lo": round(lo, 6),
             "k": (t.get("cuisine") or "").replace("_", " ").replace(";", ", "), "a": ad, "h": t.get("opening_hours", ""),
             "m": (force or {}).get("m") or "Podľa OpenStreetMap, nezávisle neoverené."}
    else:
        tr = t.get("tourism"); hi = t.get("historic"); am = t.get("amenity"); le = t.get("leisure"); na = t.get("natural")
        cat = {"museum": "museum", "gallery": "gallery", "viewpoint": "viewpoint", "zoo": "zoo", "attraction": "attraction",
               "theme_park": "attraction", "aquarium": "attraction"}.get(tr)
        if hi in ("castle", "fort", "manor"): cat = "castle"
        elif hi in ("monument", "ruins", "archaeological_site"): cat = "monument"
        elif hi == "church": cat = "church"
        if am == "place_of_worship": cat = "church"
        elif am in ("theatre", "arts_centre"): cat = "theatre"
        if le in ("park", "garden", "nature_reserve"): cat = "park"
        if na in ("peak", "beach", "cave_entrance"): cat = "nature"
        if not cat or t.get("attraction") == "animal" or t.get("memorial"): return
        if cat in ("museum", "gallery", "castle"): good = wp or t.get("wikidata") or web
        elif cat == "attraction": good = wp or web
        elif cat in ("nature", "viewpoint", "zoo"): good = True
        else: good = wp
        if not good: return
        p = {"n": nm, "t": "a", "cat": cat, "la": round(la, 6), "lo": round(lo, 6), "k": tr or hi or am or le or na or "", "a": ad,
             "h": t.get("opening_hours", ""), "m": t.get("description:sk") or t.get("description") or "", "wp": wp}
    if web: p["u"] = web
    if menu: p["mu"] = menu
    p["i"] = "%s%s" % ((e.get("type") or "x")[0], e.get("id"))
    dk = (nm.lower(), round(la, 3), round(lo, 3))
    if dk in out.names: return
    out.names.add(dk)
    out.tile(key(tk((la, lo))))["p"].append(p)

def process(els, out):
    for e in els:
        t = e.get("tags", {}); ty = e.get("type"); eid = (ty, e.get("id"))
        has_geom = "geometry" in e or any("geometry" in m for m in e.get("members", []))
        if has_geom and eid not in out.sg and t:
            out.sg.add(eid)
            if ty == "way":
                pts = geom(e)
                if len(pts) < 2: pass
                elif t.get("highway") in (ROADS.split("|")):
                    out.line(pts, CLS.get(t["highway"], 2), t.get("name", ""))
                elif t.get("waterway") in ("river", "canal"): out_wl(out, pts)
                elif t.get("building"): out.poly(pts, "b", 0.00001)
                elif t.get("natural") == "water" or t.get("waterway") in ("riverbank", "dock") or t.get("landuse") == "reservoir":
                    out.poly(pts, "wt", 0.00002)
                elif t.get("leisure") in ("park", "garden", "nature_reserve") or t.get("natural") == "wood" or t.get("landuse") == "forest":
                    out.poly(pts, "pk", 0.00002)
            elif ty == "relation":
                outer = [geom(m) for m in e.get("members", []) if m.get("role") == "outer" and m.get("geometry")]
                layer = "wt" if (t.get("natural") == "water" or t.get("waterway") == "riverbank") else "pk"
                for ring in stitch(outer): out.poly(ring, layer, 0.00002)
        if (ty == "node" or "center" in e or (ty in ("way", "relation") and not has_geom)) and t:
            if eid not in out.sp:
                out.sp.add(eid); poi(e, out)

def out_wl(out, pts):
    pts = dp(pts, 0.00002)
    if len(pts) < 2: return
    out.tile(key(tk(pts[0])))["wl"].append([list(x) for x in pts])

def query(bb):
    b = "%f,%f,%f,%f" % bb
    return ("[out:json][timeout:60][maxsize:1073741824];(way[\"highway\"~\"^(%s)$\"](%s);way[\"building\"](%s);"
            "way[\"leisure\"~\"^(park|garden|nature_reserve)$\"](%s);way[\"natural\"~\"^(water|wood)$\"](%s);"
            "way[\"landuse\"~\"^(forest|reservoir)$\"](%s);way[\"waterway\"~\"^(river|canal|riverbank|dock)$\"](%s);"
            "rel[\"leisure\"~\"^(park|garden)$\"](%s);rel[\"natural\"=\"water\"](%s);rel[\"waterway\"=\"riverbank\"](%s););out geom;"
            ) % ((ROADS,) + (b,) * 9) + poiq(b)

def overpass(q):
    last = None
    for a in range(ATT[0]):
        try:
            ix = (PREF[0] + a) % len(EP)
            req = urllib.request.Request(EP[ix], data=urllib.parse.urlencode({"data": q}).encode(), headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=90) as r: j = json.load(r)
            if "error" in str(j.get("remark", "")).lower(): raise RuntimeError(j["remark"])
            PREF[0] = ix
            return j
        except Exception as ex:
            last = ex; print("  retry", a + 1, str(ex)[:100], flush=True); time.sleep(8 * (a + 1))
    raise last

def probe():
    lines = ["Test pripojenia %s" % datetime.datetime.now().isoformat()]
    q = "[out:json][timeout:25];node(53.3441,-6.2675,53.3442,-6.2674);out;"
    for ep in EP:
        t0 = time.time()
        try:
            req = urllib.request.Request(ep, data=None if "status" in ep else urllib.parse.urlencode({"data": q}).encode(), headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                ct = r.headers.get("Content-Type", ""); body = r.read(700).decode("utf8", "replace")
            lines.append("HTTP200 %s %.1fs %s %r" % (ep, time.time() - t0, ct, " ".join(body.split())[:420]))
        except Exception as ex:
            lines.append("FAIL %s %.1fs %r" % (ep, time.time() - t0, ex))
    os.makedirs("data", exist_ok=True); open("data/probe.txt", "w").write("\n".join(lines) + "\n"); print("\n".join(lines))

def short(x, n=280):
    x = " ".join(x.split())
    if len(x) <= n: return x
    c = x[:n]; i = c.rfind(". ")
    return c[:i + 1] if i > 80 else c.rstrip() + "…"

def wget(u):
    req = urllib.request.Request(u, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r: return json.load(r)

def enrich(places):
    n = 0
    for p in places:
        wp = p.get("wp")
        if not wp or p.get("x"): continue
        lang, title = wp.split(":", 1); cand = [(lang, title)]
        try:
            if lang != "sk":
                j = wget("https://%s.wikipedia.org/w/api.php?action=query&titles=%s&prop=langlinks&lllang=sk&format=json&redirects=1" % (lang, urllib.parse.quote(title)))
                for pg in j["query"]["pages"].values():
                    for ll in pg.get("langlinks", []): cand.insert(0, ("sk", ll["*"]))
        except Exception as ex: print("  wiki langlinks zlyhalo", title, str(ex)[:60], flush=True)
        for lg, tt in cand:
            try:
                j = wget("https://%s.wikipedia.org/api/rest_v1/page/summary/%s" % (lg, urllib.parse.quote(tt.replace(" ", "_"))))
                if j.get("extract"): p["x"] = short(j["extract"]); p["xl"] = lg; n += 1; break
            except Exception as ex: print("  wiki zlyhalo", lg, tt, str(ex)[:60], flush=True)
        time.sleep(0.2)
    print("Popisy z Wikipedie:", n, flush=True)

def _norm(n): return re.sub(r"[^a-z0-9áäčďéíľĺňóôŕšťúýž]", "", n.lower())

def _kmd(a, b, c, d):
    r = math.pi / 180; x = (d - b) * r * math.cos((a + c) / 2 * r); y = (c - a) * r
    return math.hypot(x, y) * 6371

def dedupe_places(P):
    """Zluci zaznamy toho isteho miesta: rovnaky nazov do 150 m, alebo jeden nazov obsahuje druhy do 60 m."""
    n = len(P); par = list(range(n))
    def f(i):
        while par[i] != i: par[i] = par[par[i]]; i = par[i]
        return i
    for i in range(n):
        for j in range(i + 1, n):
            na, nb = _norm(P[i]["n"]), _norm(P[j]["n"])
            if not na or not nb: continue
            d = _kmd(P[i]["la"], P[i]["lo"], P[j]["la"], P[j]["lo"])
            if (na == nb and d < 0.15) or ((na.startswith(nb) or nb.startswith(na)) and d < 0.06): par[f(i)] = f(j)
    groups = {}
    for i in range(n): groups.setdefault(f(i), []).append(P[i])
    out = []
    for g in groups.values():
        score = lambda p: (1 if p.get("m") and not p["m"].startswith("Podľa") else 0, 1 if p.get("x") else 0, bool(p.get("mu")) + bool(p.get("u")), len(p["n"]))
        g.sort(key=score, reverse=True); k = g[0]
        for o in g[1:]:
            for fld in ("u", "mu", "x", "xl", "a", "h", "wp"):
                if o.get(fld) and not k.get(fld): k[fld] = o[fld]
        out.append(k)
    return out

def pkey(p): return (p["n"].lower(), round(p["la"], 3), round(p["lo"], 3))

def collect_places(d):
    seen = set(); allp = []
    for fn in sorted(os.listdir(d)):
        if re.match(r"^-?\d+_-?\d+\.json$", fn):
            for p in json.load(open(os.path.join(d, fn), encoding="utf-8"))["p"]:
                if pkey(p) not in seen: seen.add(pkey(p)); allp.append(p)
    return allp

def keep_old_text(cid, allp):
    try: old = {pkey(p): p for p in json.load(open("data/%s-places.json" % cid, encoding="utf-8"))}
    except Exception: return
    for p in allp:
        o = old.get(pkey(p))
        if o and o.get("x") and not p.get("x"): p["x"] = o["x"]; p["xl"] = o.get("xl", "")

def make_overview(d):
    R = []; RC = []; RN = []; PK = []; WT = []; WL = []; seen = set()
    for fn in sorted(os.listdir(d)):
        if not re.match(r"^-?\d+_-?\d+\.json$", fn): continue
        t = json.load(open(os.path.join(d, fn), encoding="utf-8"))
        for r, c, n in zip(t["r"], t["rc"], t["rn"]):
            if c > 1: continue
            pts = dp([tuple(x) for x in r], 0.0004)
            if len(pts) >= 2: R.append([list(p) for p in pts]); RC.append(c); RN.append(n if c == 0 else "")
        for key_, dst, minsz in (("pk", PK, 0.003), ("wt", WT, 0.002), ("wl", WL, 0)):
            for poly in t[key_]:
                la = [p[0] for p in poly]; lo = [p[1] for p in poly]
                if minsz and max(la) - min(la) < minsz and max(lo) - min(lo) < minsz: continue
                k = (key_, json.dumps(poly[:3]))
                if k in seen: continue
                seen.add(k); pts = dp([tuple(x) for x in poly], 0.0003)
                if len(pts) >= (4 if key_ != "wl" else 2): dst.append([list(p) for p in pts])
    json.dump({"r": R, "rc": RC, "rn": RN, "pk": PK, "wt": WT, "wl": WL}, open(d + "/overview.json", "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("Prehlad: %d ciest, %d parkov, %d vody, %.2f MB" % (len(R), len(PK), len(WT), os.path.getsize(d + "/overview.json") / 1e6))

def places_mode(cid, c):
    out = Out(); s, w, n, e = c["bbox"]; sl, so = 0.07, 0.1
    la = s
    while la < n:
        lo = w
        while lo < e:
            bb = "%f,%f,%f,%f" % (la, lo, la + sl, lo + so)
            try: process(overpass("[out:json][timeout:90];" + poiq(bb))["elements"], out)
            except Exception as ex: print("  zlyhalo:", str(ex)[:100], flush=True)
            lo += so; time.sleep(2)
        la += sl
    allp = []; seen = set()
    for t in out.t.values():
        for p in t["p"]:
            if pkey(p) not in seen: seen.add(pkey(p)); allp.append(p)
    # overene podniky zo zoznamu data/curated-<id>.json (hladaju sa podla nazvu)
    cur = []
    try: ents = json.load(open("data/curated-%s.json" % cid, encoding="utf-8"))
    except Exception: ents = []
    if ents:
        bbq = "%f,%f,%f,%f" % tuple(c["bbox"]); cl = ""
        for en in ents:
            cl += ('nwr["name"~"%s",i]["amenity"~"^(restaurant|cafe|fast_food|bar|pub|ice_cream|food_court)$"](%s);'
                   'nwr["name"~"%s",i]["shop"~"^(bakery|pastry|confectionery|deli|health_food|supermarket|convenience)$"](%s);') % (en["rx"], bbq, en["rx"], bbq)
        try:
            els = overpass("[out:json][timeout:120];(" + cl + ");out center tags;")["elements"]
            for en in ents:
                hit = 0
                for e2 in els:
                    nm2 = (e2.get("tags") or {}).get("name", "")
                    if nm2 and re.search(en["rx"], nm2, re.I):
                        o2 = Out(); poi(e2, o2, force={"t": en["t"], "m": en.get("m", "")})
                        for t2 in o2.t.values(): cur += t2["p"]; hit += len(t2["p"])
                if not hit and en.get("street"):
                    try:
                        q2 = '[out:json][timeout:60];nwr["addr:street"="%s"]["addr:housenumber"~"(^|/)%s$"](%s);out center tags;' % (en["street"], en["hn"], bbq)
                        for e0 in overpass(q2)["elements"][:1]:
                            la0 = e0.get("lat", (e0.get("center") or {}).get("lat")); lo0 = e0.get("lon", (e0.get("center") or {}).get("lon"))
                            if la0 is None: continue
                            tg = dict(en.get("tags") or {"amenity": "restaurant"}); tg.update({"name": en["name"], "addr:street": en["street"], "addr:housenumber": en["hn"]})
                            o2 = Out(); poi({"type": "node", "id": e0["id"], "lat": la0, "lon": lo0, "tags": tg}, o2, force={"t": en["t"], "m": en.get("m", "")})
                            for t2 in o2.t.values(): cur += t2["p"]; hit += len(t2["p"])
                    except Exception as ex: print("  adresa zlyhala:", str(ex)[:100], flush=True)
                print("  zoznam:", en["rx"], "->", hit, "miest", flush=True)
        except Exception as ex: print("  zoznam zlyhal:", str(ex)[:120], flush=True)
    ci = {p.get("i") for p in cur}
    allp = [p for p in allp if p.get("i") not in ci] + cur
    seen = set(); ap2 = []
    for p in allp:
        if pkey(p) not in seen: seen.add(pkey(p)); ap2.append(p)
    allp = ap2
    if len(allp) < 5: sys.exit("Podozrivo malo miest (%d), nezapisujem." % len(allp))
    allp = dedupe_places(allp)
    keep_old_text(cid, allp); enrich(allp)
    json.dump(allp, open("data/%s-places.json" % cid, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("Miesta:", len(allp), "bezlepkove:", sum(1 for p in allp if p["t"] != "a"), "s webom:", sum(1 for p in allp if p.get("u")), "s menu:", sum(1 for p in allp if p.get("mu")))

MAXD = [1]; ATT = [3]

def fetch_area(bb, out, depth):
    try:
        process(overpass(query(bb))["elements"], out); return True
    except Exception as ex:
        print("  zlyhalo:", str(ex)[:120], flush=True)
        if depth < MAXD[0]:
            la, lo, la2, lo2 = bb; ml = (la + la2) / 2; mo = (lo + lo2) / 2; ok = True
            for sb in [(la, lo, ml, mo), (la, mo, ml, lo2), (ml, lo, la2, mo), (ml, mo, la2, lo2)]:
                ok = fetch_area(sb, out, depth + 1) and ok
                time.sleep(3)
            return ok
        return False

def merge_tile(old, new):
    seen = set(json.dumps([c, n, r]) for r, c, n in zip(old["r"], old["rc"], old["rn"]))
    for r, c, n in zip(new["r"], new["rc"], new["rn"]):
        k = json.dumps([c, n, r])
        if k not in seen: seen.add(k); old["r"].append(r); old["rc"].append(c); old["rn"].append(n)
    for L in ("b", "pk", "wt", "wl"):
        sl = set(json.dumps(x) for x in old[L])
        for x in new[L]:
            j = json.dumps(x)
            if j not in sl: sl.add(j); old[L].append(x)
    sp = set((p["n"].lower(), round(p["la"], 3), round(p["lo"], 3)) for p in old["p"])
    for p in new["p"]:
        k = (p["n"].lower(), round(p["la"], 3), round(p["lo"], 3))
        if k not in sp: sp.add(k); old["p"].append(p)
    return old

def write_tiles(d, out, merge):
    os.makedirs(d, exist_ok=True)
    for k, t in out.t.items():
        if not any(t.values()): continue
        fn = "%s/%s.json" % (d, k)
        if merge and os.path.exists(fn): t = merge_tile(json.load(open(fn, encoding="utf-8")), t)
        open(fn, "w", encoding="utf-8").write(json.dumps(t, ensure_ascii=False, separators=(",", ":")))

def main():
    cid = sys.argv[1]
    if cid == "probe": return probe()
    areas = None; mode = None
    if ":" in cid:
        cid, al = cid.split(":", 1)
        if al in ("places", "overview"): mode = al
        else:
            areas = [int(x) for x in al.split(",") if x.strip()]; MAXD[0] = 2; ATT[0] = 5
    cities = json.load(open("data/cities.json"))
    c = next((x for x in cities if x["id"] == cid), None)
    if not c: sys.exit("Mesto %s nie je v data/cities.json" % cid)
    if mode == "places": return places_mode(cid, c)
    if mode == "overview": return make_overview("data/" + cid)
    out = Out(); incomplete = []
    s, w, n, e = c["bbox"]; cs, cw = 2 * TH, 2 * TW
    grid = []; la = math.floor(s / cs) * cs
    while la < n:
        lo = math.floor(w / cw) * cw
        while lo < e: grid.append((la, lo)); lo += cw
        la += cs
    if "--input" in sys.argv:
        process(json.load(open(sys.argv[sys.argv.index("--input") + 1]))["elements"], out)
    else:
        targets = list(enumerate(grid, 1)) if areas is None else [(i, grid[i - 1]) for i in areas if 1 <= i <= len(grid)]
        print("Dlazdicovych oblasti:", len(targets), flush=True); fails = 0
        for j, (i, (la, lo)) in enumerate(targets, 1):
            print("Oblast %d (%d/%d)" % (i, j, len(targets)), flush=True)
            if fetch_area((la, lo, la + cs, lo + cw), out, 0): fails = 0
            else:
                incomplete.append(i); fails += 1
                if fails >= 3 and areas is None: sys.exit("Prilis vela zlyhani za sebou, koncim.")
            time.sleep(3 if areas else 2)
    d = "data/" + cid
    if areas is None: shutil.rmtree(d, ignore_errors=True)
    write_tiles(d, out, areas is not None)
    idx = {}
    for fn in os.listdir(d):
        if re.match(r"^-?\d+_-?\d+\.json$", fn): idx[fn[:-5]] = os.path.getsize(os.path.join(d, fn))
    bb = c["bbox"]
    json.dump({"id": cid, "name": c["name"], "tw": TW, "th": TH, "center": [(bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2],
               "built": datetime.datetime.now().strftime("%Y-%m-%d.%H%M"), "tiles": idx}, open(d + "/index.json", "w"), ensure_ascii=False, separators=(",", ":"))
    allp = dedupe_places(collect_places(d)); keep_old_text(cid, allp)
    json.dump(allp, open("data/%s-places.json" % cid, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    make_overview(d)
    print("Neuplne oblasti:", incomplete)
    print("Hotovo: %d dlazdic, %.1f MB" % (len(idx), sum(idx.values()) / 1e6))

if __name__ == "__main__": main()
