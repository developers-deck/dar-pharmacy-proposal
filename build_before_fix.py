#!/usr/bin/env python3
"""Regenerates index.html (+ assets/) and proposal.pdf for the Dar es Salaam pharmacy proposal.

Data sources (all real, nothing invented):
  src/page.tsx          snapshot of the Grok Bot Page source (spots, candidates, picks, caveats, context)
  gmaps-live-traffic.md live traffic snapshots
  site-crops/           satellite crops (Esri World Imagery z19)
  page_cands.json       crop path per candidate
  ground-checklist.md   optional appendix
Usage: python3 build.py [--no-pdf]
"""
import re, json, os, sys, shutil, subprocess, html, datetime, zoneinfo, math

HERE = os.path.dirname(os.path.abspath(__file__))
RESEARCH = "/workspace/tanzania-pharmacy-market"
SRC = os.path.join(HERE, "src", "page.tsx")
if not os.path.exists(SRC):
    SRC = os.path.join(HERE, "src", "page.tsx.txt")
CROPS = os.path.join(RESEARCH, "site-crops")
LIVE_MD = os.path.join(RESEARCH, "gmaps-live-traffic.md")
CHECKLIST = os.path.join(RESEARCH, "ground-checklist.md")
CANDS_JSON = os.path.join(RESEARCH, "resite", "page_cands.json")
ASSETS = os.path.join(HERE, "assets")
e = html.escape

# ---------------------------------------------------------------- parse the Page source
raw = open(SRC, encoding="utf-8").read()
i0 = raw.index('import {')
i1 = raw.rfind('</cursor_untrusted_data')
src = raw[i0:i1 if i1 > 0 else None]

def js_to_json(s):
    tok = re.compile(r'"(?:[^"\\]|\\.)*"|([A-Za-z_]\w*)\s*:')
    s = tok.sub(lambda m: m.group(0) if m.group(1) is None else '"%s":' % m.group(1), s)
    return re.sub(r'"(?:[^"\\]|\\.)*"|,(\s*[}\]])', lambda m: m.group(0) if m.group(1) is None else m.group(1), s)

spots = []
blk = src[src.index("const spots: Spot[] = ["):]
blk = blk[:blk.index("\n];")]
for line in blk.splitlines():
    line = line.strip()
    if line.startswith("{ n:"):
        spots.append(json.loads(js_to_json(line.rstrip(","))))
RS = json.loads(re.search(r"const RS: [^=]+= (\{.*\});\n", src).group(1))
IMG = json.loads(re.search(r"const IMG: [^=]+= (\{.*\});\n", src).group(1))
assert len(spots) >= 41, len(spots)

def pct(vals, v, higher_better):
    below = len([x for x in vals if (x < v if higher_better else x > v)])
    eq = len([x for x in vals if x == v])
    return (below + 0.5 * eq) / len(vals)

def area_km2(z): return math.pi * (2.5 if z == "Suburb" else 1.0) ** 2
radius = lambda z: "2.5 km" if z == "Suburb" else "1 km"
pd_ = [s["phN"] / area_km2(s["z"]) for s in spots]
bd_ = [s["bN"] / area_km2(s["z"]) for s in spots]
pops = [s["pop"] for s in spots]
for i, s in enumerate(spots):
    r = RS.get(s["n"])
    if r and r["c"] and r["s"] != "drop":
        s["la"], s["ln"] = r["c"][0][0], r["c"][0][1]
        c1 = r["c"][1] if len(r["c"]) > 1 else r["c"][0]
        s["rla"], s["rln"] = c1[0], c1[1]
    s["score"] = round((45 * pct(pd_, pd_[i], False) + 25 * pct(bd_, bd_[i], True) + 30 * pct(pops, s["pop"], True)) * 10) / 10
order = sorted(spots, key=lambda s: -s["score"])
for s in spots: s["rank"] = [o["n"] for o in order].index(s["n"]) + 1
by_name = {s["n"]: s for s in spots}
ranked = sorted(spots, key=lambda s: s["rank"])

gm = lambda la, ln: "https://www.google.com/maps?q=%.6f,%.6f" % (la, ln)
def top1(n):
    r = RS.get(n); s = by_name[n]
    if r and r["c"] and r["s"] != "drop": return gm(r["c"][0][0], r["c"][0][1])
    return gm(s["la"], s["ln"])
def qualifying(n): return len([c for c in RS[n]["c"] if c[5] != "X"]) if n in RS else 0
def status_text(n):
    r = RS.get(n)
    if not r: return "Not re-sited (map fetch timed out); original point shown"
    if r["s"] == "drop": return "Dropped: no building within 45 m of the road; needs a ground visit"
    if r["s"] == "residential": return "%d built points, all houses on residential roads with no named businesses; needs a ground visit" % qualifying(n)
    if r["s"] == "few": return "Only %d qualifying built frontages (fewer than 6; none invented)" % qualifying(n)
    return "%d qualifying built frontages" % qualifying(n)
VERD = {"C": ("Built frontage confirmed", "ok"), "B": ("Built; no named business within 60 m", ""),
        "X": ("No built frontage at the point", "bad"), "U": ("Imagery unclear; ground visit", "warn"),
        "N": ("Built in OSM; imagery not reviewed", "")}

def section_slice(a, b=None):
    i = src.index(a); j = src.index(b, i + 1) if b else len(src)
    return src[i:j]
def strings(block):
    return [json.loads('"%s"' % m.group(1)) if '\\' in m.group(1) else m.group(1)
            for m in re.finditer(r'^\s*"((?:[^"\\]|\\.)*)",?\s*$', block, re.M)]

# top picks (template literals)
def eval_tpl(t):
    t = re.sub(r'\$\{scored\.find\(\(s\) => s\.n(?: === "([^"]+)"|\.startsWith\("([^"]+)"\))\)\?\.score\.toFixed\(1\)\}',
               lambda m: "%.1f" % next(s["score"] for s in spots if (s["n"] == m.group(1) if m.group(1) else s["n"].startswith(m.group(2)))), t)
    t = re.sub(r'\$\{top1\("([^"]+)"\)\}', lambda m: top1(m.group(1)), t)
    assert "${" not in t, t[:200]
    return t
def pick_items(a, b):
    blk = section_slice(a, b)
    out = []
    for line in blk.splitlines():
        l = line.strip().rstrip(",")
        if l.startswith("`") and l.endswith("`"):
            raw_t = l[1:-1]
            m = re.search(r'top1\("([^"]+)"\)', raw_t)
            out.append((eval_tpl(raw_t), m.group(1) if m else None))
        elif l.startswith('"') and l.endswith('"') and len(l) > 60:
            out.append((json.loads(l), None))
    return out
picks_inner = pick_items('<Section heading="Inner city">', '<Section heading="Suburbs">')
picks_sub = pick_items('<Section heading="Suburbs">', 'id="table"')
caveats = strings(section_slice('<Section heading="Data caveats"', '<Section heading="Market, licensing'))
market = strings(section_slice('<Section heading="Market and demand">', '<Section heading="Licensing">'))
licensing = strings(section_slice('<Section heading="Licensing">', '<Section heading="Costs and risks">'))
costs = strings(section_slice('<Section heading="Costs and risks">', '<Section heading="Sources"'))
sources = re.findall(r'\{ title: "([^"]+)", href: "([^"]+)", site: "([^"]+)" \}', section_slice('<Section heading="Sources"'))
assert picks_inner and picks_sub and caveats and market and licensing and costs and sources
footnote_150 = "The Pharmacy Council's 150 m spacing rule was ignored when picking sites, and the Council may still enforce it."
assert "150 m spacing rule was ignored" in src

# live traffic
live = sorted([s for s in spots if s["lm"] is not None], key=lambda s: s["lm"])
untimed = [s for s in spots if s["lm"] is None and s["lt"] == "" and "No live reading" not in s["lv"]]
snaps = []
if os.path.exists(LIVE_MD):
    cur = None
    for line in open(LIVE_MD, encoding="utf-8").read().splitlines():
        if line.startswith("## "): cur = {"h": line[3:].strip(), "p": [], "rows": []}; snaps.append(cur)
        elif cur is not None:
            if line.startswith("|") and not line.startswith("|---") and not line.startswith("| Spot"):
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                if len(cells) >= 3: cur["rows"].append(cells[:3])
            elif line.strip() and not line.startswith("|"): cur["p"].append(line.strip())

# ---------------------------------------------------------------- assets (crops)
if os.path.isdir(ASSETS): shutil.rmtree(ASSETS)
os.makedirs(ASSETS)
CROP_MAP = {}
_sr = os.path.join(RESEARCH, "sites-resited.md")
if os.path.exists(_sr):
    for m in re.finditer(r"\| \d+ \| \[(-?[\d.]+),(-?[\d.]+)\]\([^)]*\) \|.*?\| (\d+_c\d+\.jpg) \|\s*$", open(_sr, encoding="utf-8").read(), re.M):
        CROP_MAP[(round(float(m.group(1)), 6), round(float(m.group(2)), 6))] = m.group(3)
def crop_for(n, c):
    fn = CROP_MAP.get((round(c[0], 6), round(c[1], 6)))
    if fn and os.path.exists(os.path.join(CROPS, fn)):
        shutil.copy(os.path.join(CROPS, fn), os.path.join(ASSETS, fn)); return "assets/" + fn
    return None
def strip_for(n):
    k = IMG.get(n)
    if not k: return None
    p = os.path.join(CROPS, "strip_%s.jpg" % k)
    if os.path.exists(p): shutil.copy(p, os.path.join(ASSETS, os.path.basename(p))); return "assets/strip_%s.jpg" % k

# ---------------------------------------------------------------- html helpers
URL = re.compile(r'https?://[^\s]+')
def linkify(text):
    out, pos = [], 0
    for m in URL.finditer(text):
        u = m.group(0)
        while u and (u[-1] in ".,;" or (u[-1] == ")" and u.count("(") < u.count(")"))): u = u[:-1]
        out.append(e(text[pos:m.start()]))
        lab = "Open in Google Maps" if "google.com/maps" in u else "Source: " + re.sub(r"^www\.", "", u.split("/")[2])
        out.append('<a class="lnk" href="%s" target="_blank" rel="noopener">%s</a>' % (e(u, quote=True), e(lab)))
        pos = m.start() + len(u)
        # keep trailing punctuation
    out.append(e(text[pos:]))
    s = "".join(out)
    return s.replace(": <a", " <a") if False else s
def fmt(n): return "{:,}".format(n)
def tag(n, flag):
    r = RS.get(n)
    if not r: return " (pin to verify)" if flag else " (not re-sited)"
    if r["s"] == "drop": return " (dropped)"
    if r["s"] == "residential": return " (no frames found)"
    return ""
def mapl(la, ln, label=None):
    return '<a class="lnk" href="%s" target="_blank" rel="noopener">%s</a>' % (gm(la, ln), label or "%.6f, %.6f" % (la, ln))

ICON = {
 "target": '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/><path d="M12 1v4M12 19v4M1 12h4M19 12h4"/></svg>',
 "layers": '<svg viewBox="0 0 24 24"><path d="M12 2 2 7l10 5 10-5-10-5z"/><path d="m2 17 10 5 10-5M2 12l10 5 10-5"/></svg>',
 "traffic": '<svg viewBox="0 0 24 24"><rect x="8" y="2" width="8" height="20" rx="3"/><circle cx="12" cy="7" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="12" cy="17" r="1.5"/></svg>',
 "pin": '<svg viewBox="0 0 24 24"><path d="M12 22s7-6.2 7-12a7 7 0 1 0-14 0c0 5.8 7 12 7 12z"/><circle cx="12" cy="10" r="2.5"/></svg>',
 "pill": '<svg viewBox="0 0 24 24"><rect x="2.5" y="8" width="19" height="8" rx="4" transform="rotate(-40 12 12)"/><path d="m9 9 6 6" /></svg>',
 "people": '<svg viewBox="0 0 24 24"><circle cx="9" cy="8" r="3.5"/><path d="M2 21c0-4 3-6.5 7-6.5s7 2.5 7 6.5"/><circle cx="17.5" cy="9" r="2.5"/><path d="M17 14.5c3 .3 5 2.3 5 5.5"/></svg>',
 "moon": '<svg viewBox="0 0 24 24"><path d="M21 13A9 9 0 1 1 11 3a7 7 0 0 0 10 10z"/></svg>',
 "car": '<svg viewBox="0 0 24 24"><path d="M3 16v-4l2-5h14l2 5v4"/><path d="M3 16h18v3H3z"/><circle cx="7.5" cy="16" r="1"/><circle cx="16.5" cy="16" r="1"/></svg>',
 "alert": '<svg viewBox="0 0 24 24"><path d="M12 3 2 21h20L12 3z"/><path d="M12 10v5M12 18h.01"/></svg>',
 "check": '<svg viewBox="0 0 24 24"><path d="m4 12 5 5L20 6"/></svg>',
 "dl": '<svg viewBox="0 0 24 24"><path d="M12 3v12m0 0-5-5m5 5 5-5M4 20h16"/></svg>',
 "scale": '<svg viewBox="0 0 24 24"><path d="M12 3v18M5 21h14M5 7h14M5 7l-3 7a3.5 3.5 0 0 0 6 0L5 7zM19 7l-3 7a3.5 3.5 0 0 0 6 0l-3-7z"/></svg>',
}
def ic(k): return '<span class="ic">%s</span>' % ICON[k]

# ---------------------------------------------------------------- content
tz = zoneinfo.ZoneInfo("Africa/Dar_es_Salaam")
now = datetime.datetime.now(tz)
updated = now.strftime("%-d %B %Y, %H:%M") + " EAT"
n_spots = len(spots)
n_resited = len([n for n, r in RS.items() if r["s"] != "drop" and r["c"]])
n_cands = sum(len(r["c"]) for r in RS.values())
suburbs = [s for s in spots if s["z"] == "Suburb"]; inner = [s for s in spots if s["z"] != "Suburb"]
best = ranked[0]

# ---- profile cards
profile_pick_names = []
def profile_card(text, n, idx):
    s = by_name[n]; r = RS.get(n)
    cands = (r["c"][:3] if r and r["s"] != "drop" else [])
    rows = ""
    crops = ""
    for k, c in enumerate(cands, 1):
        v = VERD.get(c[5], ("", ""))
        near = "none mapped" if c[4] < 0 else "%d m" % c[4]
        rows += '<tr><td>#%d</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' % (
            k, mapl(c[0], c[1]), e(c[2]), e(c[3]) or "&mdash;", '<span class="chip %s">%s</span>' % (v[1], e(v[0])))
        cp = crop_for(n, c)
        if cp: crops += '<figure><img loading="lazy" src="%s" alt="Satellite crop of %s spot %d"><figcaption>#%d</figcaption></figure>' % (cp, e(n), k, k)
    strip = strip_for(n)
    if strip:
        img = '<figure class="strip"><img loading="lazy" src="%s" alt="Satellite crops of the ranked candidates for %s"><figcaption>All ranked candidates. Esri World Imagery z19, about 75 m across each crop; numbers match the ranking.</figcaption></figure>' % (strip, e(n))
    elif crops:
        img = '<div class="crops">%s</div><p class="cap">Esri World Imagery z19, about 75 m across each crop; numbers match the table.</p>' % crops
    else: img = ""
    if cands:
        trs = "".join('<tr><td>#%d</td><td>%s</td><td>%s</td><td>%s</td><td><span class="chip %s">%s</span></td></tr>' % (
            k, mapl(c[0], c[1]), e(c[2]), e(c[3]) or "&mdash;", VERD.get(c[5], ("", ""))[1], e(VERD.get(c[5], ("", ""))[0]))
            for k, c in enumerate(cands, 1))
        table = '<div class="tbl-wrap"><table class="simple"><thead><tr><th>Spot</th><th>Point (Google Maps)</th><th>Fronts</th><th>Neighbours (OSM)</th><th>Verdict</th></tr></thead><tbody>%s</tbody></table></div>' % trs
    else:
        table = '<p class="note">No built frontage was confirmed here; the original point is %s and needs a ground visit.</p>' % mapl(s["la"], s["ln"])
    lt = ("%s (%s)" % (s["lv"], s["lt"])) if s["lt"] else s["lv"]
    stats = [("Score", "%.1f" % s["score"], "rank %d of %d" % (s["rank"], n_spots)),
             ("Pharmacies", s["ph"], "within " + radius(s["z"])),
             ("Bars and pubs", s["b"], "within " + radius(s["z"])),
             ("Ward population", fmt(s["pop"]), "2022 census, %s" % s["ward"]),
             ("Parking", s["park"], "from satellite / hub rating")]
    st = "".join('<div class="mini"><b>%s</b><span>%s</span><i>%s</i></div>' % (e(a), e(b), e(c)) for a, b, c in stats)
    body = linkify(text)
    return '''<article class="profile reveal" id="p%d"><header><span class="num">%02d</span><div><h4>%s</h4><p class="sub">%s &middot; %s</p></div></header>
<div class="stats">%s</div><p class="lead-p">%s</p>
<dl class="facts"><div><dt>Nearest pharmacy</dt><dd>%s</dd></div><div><dt>Typical traffic</dt><dd>%s</dd></div><div><dt>Live traffic</dt><dd>%s</dd></div><div><dt>Parking</dt><dd>%s</dd></div><div><dt>Re-siting result</dt><dd>%s</dd></div></dl>
<h5>Top building spots</h5>%s%s</article>''' % (
        idx, idx, e(n), e(s["z"]), e(s["ward"] + " ward"), st, body, e(s["near"]), e(s["typ"]), e(lt), e(s["pk"]), e(status_text(n)), table, img)

profiles_html = ""; idx = 0; extras = []
for title, items in (("Inner city", picks_inner), ("Suburbs", picks_sub)):
    profiles_html += '<h3 class="grp">%s</h3>' % title
    for text, n in items:
        if n and n in by_name:
            idx += 1; profiles_html += profile_card(text, n, idx)
        else:
            extras.append((title, text))
extras_html = "".join('<li><span class="tg">%s</span> %s</li>' % (e(t), linkify(x)) for t, x in extras)

# ---- ranking table
rank_rows = ""
for s in ranked:
    rank_rows += '<tr><td class="r">%d</td><td><b>%s</b>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td class="sc"><span>%.1f</span></td><td>%s</td></tr>' % (
        s["rank"], e(s["n"]), e(tag(s["n"], s.get("flag"))), e(s["z"]), e("%s (%s)" % (s["ph"], radius(s["z"]))), e(s["b"]),
        fmt(s["pop"]), e(s["park"]), e(s["near"]), s["score"], mapl(s["la"], s["ln"], "#1 point"))
rank_table = '''<div class="tbl-wrap"><table class="rank"><thead><tr><th>#</th><th>Area</th><th>Zone</th><th>Pharmacies</th><th>Bars &amp; pubs</th><th>2022 pop.</th><th>Parking</th><th>Nearest pharmacy</th><th>Score</th><th>Map</th></tr></thead><tbody>%s</tbody></table></div>''' % rank_rows

# ---- appendix: candidates
app = ""
for s in ranked:
    n = s["n"]; r = RS.get(n)
    inner_html = ""
    if r and r["c"]:
        rows = "".join('<tr><td>%d</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s m</td><td>%s</td></tr>' % (
            k, mapl(c[0], c[1]), e(c[2]), e(c[3]) or "&mdash;", "none mapped" if c[4] < 0 else "%d m" % c[4], e(c[6]), c[7],
            e(VERD.get(c[5], ("", ""))[0])) for k, c in enumerate(r["c"], 1))
        inner_html = '<div class="tbl-wrap"><table class="simple"><thead><tr><th>#</th><th>Point</th><th>Fronts</th><th>Neighbours (OSM)</th><th>Nearest OSM pharmacy</th><th>Parking (OSM)</th><th>Moved</th><th>Verdict</th></tr></thead><tbody>%s</tbody></table></div>' % rows
    else:
        inner_html = '<p class="note">Original point: %s &middot; runner-up %s</p>' % (mapl(s["la"], s["ln"]), mapl(s["rla"], s["rln"]))
    app += '<details class="acc"><summary><span>%d. %s</span><em>%s</em></summary><p class="note">%s</p>%s</details>' % (
        s["rank"], e(n), e(s["z"]), e(status_text(n)), inner_html)

# ---- live traffic
live_rows = "".join('<tr><td>%s</td><td>%s</td><td>%s</td></tr>' % (e(s["lt"]), e(s["n"]), e(s["lv"])) for s in live) + \
            "".join('<tr><td>Time not recorded</td><td>%s</td><td>%s</td></tr>' % (e(s["n"]), e(s["lv"])) for s in untimed)
snap_html = ""
for sn in snaps:
    snap_html += '<details class="acc"><summary><span>%s</span><em>%d spots</em></summary>%s<div class="tbl-wrap"><table class="simple"><thead><tr><th>Spot</th><th>Live roads and colours</th><th>Time (EAT)</th></tr></thead><tbody>%s</tbody></table></div></details>' % (
        e(sn["h"]), len(sn["rows"]), "".join("<p class='note'>%s</p>" % e(p) for p in sn["p"]),
        "".join("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % tuple(e(x) for x in r_) for r_ in sn["rows"]))

# ---- checklist (optional)
checklist_html = ""
if os.path.exists(CHECKLIST):
    def inl(x):
        x=e(x); x=re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", x); return x
    def md(t):
        out, ul, tbl = [], False, []
        def flush():
            nonlocal tbl
            if not tbl: return
            rows=[r for r in tbl if not re.match(r"^\|[-| :]+\|$", r)]
            h='<div class="tbl-wrap"><table class="simple">'
            for k,r in enumerate(rows):
                cells=[c.strip() for c in r.strip().strip("|").split("|")]
                tag_="th" if k==0 else "td"
                h+="<tr>"+"".join("<%s>%s</%s>"%(tag_,inl(c),tag_) for c in cells)+"</tr>"
            out.append(h+"</table></div>"); tbl=[]
        for l in t.splitlines():
            if l.strip().startswith("|"):
                if ul: out.append("</ul>"); ul=False
                tbl.append(l.strip()); continue
            flush()
            if l.startswith("#"):
                if ul: out.append("</ul>"); ul=False
                lvl=min(len(l)-len(l.lstrip("#"))+2,5); out.append("<h%d>%s</h%d>"%(lvl,inl(l.lstrip("# ")),lvl))
            elif re.match(r"\s*[-*] ", l):
                if not ul: out.append("<ul>"); ul=True
                out.append("<li>%s</li>"%inl(re.sub(r"^\s*[-*] (\[.\] )?", "", l)))
            elif l.strip():
                if ul: out.append("</ul>"); ul=False
                out.append("<p>%s</p>"%inl(l))
        flush()
        if ul: out.append("</ul>")
        return "".join(out)
    checklist_html = '<section id="checklist" class="sec"><div class="wrap"><div class="eyebrow">Appendix C</div><h2>Ground-visit checklist</h2><div class="prose">%s</div></div></section>' % md(open(CHECKLIST, encoding="utf-8").read())

def ul(items, cls=""): return '<ul class="%s">%s</ul>' % (cls, "".join("<li>%s</li>" % linkify(x) for x in items))
src_cards = "".join('<a class="card-link" href="%s" target="_blank" rel="noopener"><b>%s</b><span>%s</span></a>' % (e(h, quote=True), e(t), e(s_)) for t, h, s_ in sources)

# ---- executive summary highlights
top_inner = [by_name[n] for _, n in picks_inner if n and n in by_name][:3]
top_sub = [by_name[n] for _, n in picks_sub if n and n in by_name][:3]
CSS = r'''
:root{--teal:#0b4f4a;--teal2:#0f6b63;--mint:#d9efe9;--sand:#f7f3ec;--accent:#e0912f;--ink:#16302d;--mute:#5b6f6c;--line:#dfe7e4;--card:#fff;--ok:#1f8a5b;--warn:#b7791f;--bad:#b83b3b}
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:70px}
body{margin:0;font-family:Inter,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:var(--ink);background:#fbfaf7;line-height:1.65;font-size:16px;-webkit-font-smoothing:antialiased}
h1,h2,h3,h4{font-family:"Playfair Display",Georgia,"Times New Roman",serif;line-height:1.2;margin:0 0 .5em;color:var(--teal)}
a{color:var(--teal2)}.wrap{max-width:1120px;margin:0 auto;padding:0 24px}
.ic{display:inline-flex;width:44px;height:44px;border-radius:12px;background:var(--mint);align-items:center;justify-content:center;flex:none}
.ic svg{width:24px;height:24px;fill:none;stroke:var(--teal);stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
nav.top{position:sticky;top:0;z-index:50;background:rgba(251,250,247,.92);backdrop-filter:blur(10px);border-bottom:1px solid var(--line)}
nav.top .wrap{display:flex;align-items:center;gap:18px;height:56px}
nav.top .brand{font-family:"Playfair Display",Georgia,serif;font-weight:700;color:var(--teal);white-space:nowrap;text-decoration:none}
nav.top .links{display:flex;gap:4px;overflow-x:auto;flex:1;scrollbar-width:none}nav.top .links::-webkit-scrollbar{display:none}
nav.top .links a{padding:8px 11px;border-radius:8px;text-decoration:none;color:var(--mute);font-size:14px;white-space:nowrap;font-weight:500}
nav.top .links a:hover,nav.top .links a.on{background:var(--mint);color:var(--teal)}
.btn{display:inline-flex;align-items:center;gap:8px;background:var(--accent);color:#2a1a02!important;font-weight:600;padding:10px 18px;border-radius:999px;text-decoration:none;font-size:14px;white-space:nowrap;box-shadow:0 6px 18px -8px rgba(224,145,47,.8);transition:transform .15s}
.btn:hover{transform:translateY(-1px)}.btn svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.pdflink{}background:transparent;border:1.5px solid rgba(255,255,255,.55);color:#fff!important;box-shadow:none}
.hero{position:relative;color:#fff;overflow:hidden;background:linear-gradient(135deg,#06322f 0%,#0b4f4a 45%,#127a6c 100%);min-height:92vh;display:flex;align-items:center}
.hero:before{content:"";position:absolute;inset:0;background-image:radial-gradient(circle at 85% 15%,rgba(224,145,47,.35),transparent 38%),linear-gradient(rgba(255,255,255,.05) 1px,transparent 1px),linear-gradient(90deg,rgba(255,255,255,.05) 1px,transparent 1px);background-size:auto,48px 48px,48px 48px}
.hero:after{content:"";position:absolute;right:-120px;bottom:-140px;width:520px;height:520px;border-radius:50%;border:70px solid rgba(255,255,255,.06)}
.hero .wrap{position:relative;z-index:2;padding-top:90px;padding-bottom:90px}
.hero .kicker{letter-spacing:.18em;text-transform:uppercase;font-size:13px;color:#f3c98a;font-weight:600;margin-bottom:22px}
.hero h1{color:#fff;font-size:clamp(2.2rem,5.6vw,4.2rem);max-width:15ch;margin-bottom:.35em}
.hero p.lede{font-size:clamp(1.05rem,2vw,1.3rem);max-width:56ch;color:#d3ebe6}
.hero .meta{display:flex;flex-wrap:wrap;gap:12px 30px;margin:30px 0;color:#bfe0da;font-size:14px}
.hero .meta b{display:block;color:#fff;font-size:16px}
.hero .cta{display:flex;gap:12px;flex-wrap:wrap}
.cross{position:absolute;right:8%;top:22%;width:210px;height:210px;opacity:.12;z-index:1}
.cross:before,.cross:after{content:"";position:absolute;background:#fff;border-radius:14px}.cross:before{left:35%;width:30%;top:0;bottom:0}.cross:after{top:35%;height:30%;left:0;right:0}
.sec{padding:86px 0;border-bottom:1px solid var(--line)}.sec.alt{background:var(--sand)}
.eyebrow{color:var(--accent);font-weight:700;letter-spacing:.16em;text-transform:uppercase;font-size:12.5px;margin-bottom:10px}
.sec h2{font-size:clamp(1.8rem,3.4vw,2.6rem);max-width:22ch}
.prose{max-width:760px}.prose p{margin:0 0 1em}
h3.grp{font-size:1.6rem;margin:44px 0 18px;padding-bottom:10px;border-bottom:2px solid var(--mint)}
.stats4{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:16px;margin:30px 0}
.stat{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:22px}.stat b{display:block;font-family:"Playfair Display",Georgia,serif;font-size:2.4rem;color:var(--teal);line-height:1}.stat span{color:var(--mute);font-size:14px}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:18px}
.card{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:26px;box-shadow:0 14px 30px -24px rgba(11,79,74,.5)}
.card h4{font-size:1.2rem;margin:14px 0 6px}.card p{margin:0;color:var(--mute);font-size:15px}
.callout{background:linear-gradient(135deg,var(--teal),var(--teal2));color:#eafaf6;border-radius:18px;padding:26px 30px;margin:28px 0;display:flex;gap:18px;align-items:flex-start}
.callout b{color:#fff}.callout .ic{background:rgba(255,255,255,.14)}.callout .ic svg{stroke:#fff}
.callout.warn{background:#fff7e8;color:#5d4513;border:1px solid #f0d9a8}.callout.warn .ic{background:#fbe7bd}.callout.warn .ic svg{stroke:#8a5a0a}.callout.warn b{color:#6d4708}
.hl{list-style:none;padding:0;margin:16px 0 0}.hl li{padding:12px 0;border-top:1px solid var(--line)}.hl li span{color:var(--mute)}
.two{display:grid;grid-template-columns:1fr 1fr;gap:30px}
.method{counter-reset:m;display:grid;gap:16px}.method .step{display:flex;gap:18px;background:var(--card);border:1px solid var(--line);border-radius:16px;padding:22px}
.method .step p{margin:.2em 0 0;color:var(--mute);font-size:15px}.method h4{margin:0;font-size:1.1rem}
.weights{display:flex;height:46px;border-radius:12px;overflow:hidden;margin:20px 0 8px;font-weight:600;font-size:14px;color:#fff}
.weights div{display:flex;align-items:center;justify-content:center;padding:0 8px;text-align:center}
ul.clean{padding-left:20px;margin:0}ul.clean li{margin:0 0 10px}
.profile{background:var(--card);border:1px solid var(--line);border-radius:22px;padding:30px;margin:0 0 28px;box-shadow:0 20px 40px -32px rgba(11,79,74,.55)}
.profile>header{display:flex;gap:16px;align-items:center;margin-bottom:18px}.profile h4{margin:0;font-size:1.6rem}
.profile .num{font-family:"Playfair Display",Georgia,serif;font-size:2.2rem;color:var(--accent);font-weight:700}
.sub{margin:0;color:var(--mute);font-size:14px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-bottom:18px}
.mini{background:var(--sand);border-radius:12px;padding:12px 14px;display:flex;flex-direction:column}.mini b{font-size:11.5px;text-transform:uppercase;letter-spacing:.08em;color:var(--mute)}.mini span{font-size:1.25rem;font-weight:700;color:var(--teal)}.mini i{font-style:normal;font-size:12px;color:var(--mute)}
.lead-p{font-size:15.5px}
.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px 26px;margin:18px 0}.facts dt{font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:var(--accent);font-weight:700}.facts dd{margin:2px 0 0;font-size:14.5px}
.profile h5{margin:22px 0 10px;font-size:1rem;color:var(--teal)}
.crops{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:16px}.crops figure,figure.strip{margin:0}
.crops img,figure.strip img{width:100%;display:block;border-radius:12px;border:1px solid var(--line)}
figure.strip{margin-top:16px}figcaption,.cap{font-size:12.5px;color:var(--mute);margin-top:6px}
.tbl-wrap{overflow-x:auto;border:1px solid var(--line);border-radius:14px;background:#fff}
table{border-collapse:collapse;width:100%;font-size:14px}th{background:var(--teal);color:#fff;text-align:left;padding:11px 12px;font-weight:600;font-size:12.5px;letter-spacing:.03em;white-space:nowrap}
td{padding:10px 12px;border-top:1px solid var(--line);vertical-align:top}tbody tr:nth-child(even) td{background:#fafcfb}
table.simple td:nth-child(3),table.simple td:nth-child(4){min-width:170px}
table.rank td.r{font-weight:700;color:var(--accent)}table.rank td.sc span{display:inline-block;background:var(--mint);color:var(--teal);font-weight:700;border-radius:999px;padding:2px 10px}
table.rank{min-width:980px}
.chip{display:inline-block;padding:2px 10px;border-radius:999px;background:#eef2f1;font-size:12px;font-weight:600;color:var(--mute)}.chip.ok{background:#dff3e9;color:var(--ok)}.chip.warn{background:#fbefd5;color:var(--warn)}.chip.bad{background:#f8dede;color:var(--bad)}
.lnk{font-weight:600;word-break:break-word}.note{color:var(--mute);font-size:14px}.tg{background:var(--mint);color:var(--teal);border-radius:6px;padding:1px 8px;font-size:12px;font-weight:700;margin-right:6px}
ul.extras{padding-left:18px}ul.extras li{margin-bottom:10px}
details.acc{background:#fff;border:1px solid var(--line);border-radius:14px;margin:10px 0;padding:0 18px}details.acc[open]{padding-bottom:16px}
details.acc summary{cursor:pointer;list-style:none;display:flex;justify-content:space-between;gap:12px;padding:15px 0;font-weight:600;color:var(--teal)}details.acc summary::-webkit-details-marker{display:none}
details.acc summary em{font-style:normal;color:var(--mute);font-weight:500;font-size:13px}details.acc summary:after{content:"+";color:var(--accent);font-size:22px;line-height:1}details[open]>summary:after{content:"\2212"}
.cards-l{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:14px}.card-link{display:flex;flex-direction:column;gap:4px;background:#fff;border:1px solid var(--line);border-radius:14px;padding:18px;text-decoration:none;color:var(--ink)}.card-link:hover{border-color:var(--teal2)}.card-link span{color:var(--mute);font-size:13px}
.steps{counter-reset:s;list-style:none;padding:0;margin:0;display:grid;gap:14px}.steps li{counter-increment:s;background:#fff;border:1px solid var(--line);border-radius:14px;padding:18px 20px 18px 66px;position:relative}.steps li:before{content:counter(s);position:absolute;left:18px;top:16px;width:34px;height:34px;border-radius:50%;background:var(--teal);color:#fff;display:flex;align-items:center;justify-content:center;font-weight:700}
footer{background:#06322f;color:#a9cfc8;padding:40px 0;font-size:14px}footer a{color:#f3c98a}
.reveal{opacity:0;transform:translateY(18px);transition:opacity .7s,transform .7s}.reveal.in{opacity:1;transform:none}
@media screen and (max-width:820px){.two{grid-template-columns:1fr}.sec{padding:60px 0}.wrap{padding:0 18px}nav.top .brand{display:none}.profile{padding:20px}.crops{grid-template-columns:1fr 1fr}.cross{display:none}.hero{min-height:auto}}
@media print{
 @page{size:A4;margin:16mm 14mm 18mm;@bottom-center{content:"Retail Pharmacy Location Strategy, Dar es Salaam  |  Page " counter(page) " of " counter(pages);font:9pt Inter,Arial,sans-serif;color:#5b6f6c}}
 @page cover{margin:0}
 body{background:#fff;font-size:10.5pt;-webkit-print-color-adjust:exact;print-color-adjust:exact}
 nav.top,.cross,.btn,.pdflink,.no-print{display:none!important}.sec.alt{background:none}
 .hero{min-height:0;height:297mm;margin-bottom:0;page:cover;page-break-after:always;break-after:page;display:flex}.hero .wrap{padding-top:40mm}
 .reveal{opacity:1!important;transform:none!important}
 .sec{padding:8mm 0;border:0;page-break-before:always;break-before:page}.sec.cont{page-break-before:auto;break-before:auto}
 .wrap{max-width:none;padding:0}.profile{box-shadow:none;padding:16px;margin-bottom:12px}.profile>header,.stats,figure,.crops,h5,h3.grp{break-inside:avoid;break-after:avoid}figure,.crops,.facts{break-inside:avoid}
 .stat,.card,.step,.mini{break-inside:avoid}tr{break-inside:avoid}
 details.acc>*{display:block!important}details.acc summary:after{content:""}details.acc{break-inside:auto}
 table{font-size:8.2pt}th,td{padding:5px 6px}.tbl-wrap{overflow:visible}table.rank{min-width:0}
 a{color:inherit;text-decoration:none}.lnk{color:var(--teal2)}
 .grid2,.stats4{gap:10px}h2{font-size:20pt}.chip{border-radius:8px}
}
'''

JS = r'''
const io=new IntersectionObserver(es=>es.forEach(x=>{if(x.isIntersecting){x.target.classList.add('in');io.unobserve(x.target)}}),{threshold:.08});
document.querySelectorAll('.reveal').forEach(el=>io.observe(el));
const links=[...document.querySelectorAll('nav.top .links a[href^="#"]')];
const secs=links.map(a=>document.querySelector(a.getAttribute('href'))).filter(Boolean);
addEventListener('scroll',()=>{let cur=null;secs.forEach(s=>{if(s.getBoundingClientRect().top<120)cur=s.id});links.forEach(a=>a.classList.toggle('on',a.getAttribute('href')==='#'+cur))},{passive:true});
const openAll=()=>document.querySelectorAll('details').forEach(d=>d.open=true);
addEventListener('beforeprint',openAll);matchMedia('print').addEventListener('change',ev=>{if(ev.matches)openAll()});
if(matchMedia('print').matches)document.querySelectorAll('.reveal').forEach(el=>el.classList.add('in'));
'''

nav_items = [("summary", "Summary"), ("objectives", "Objectives"), ("method", "Method"), ("market", "Market"), ("sites", "Sites"), ("ranking", "Ranking"), ("risks", "Risks"), ("next", "Next steps"), ("appendix", "Appendices")]
nav = "".join('<a href="#%s">%s</a>' % a for a in nav_items)
DL = '<a class="btn" href="proposal.pdf" download>%s Download PDF</a>' % ICON["dl"]
DL_G = '<a class="btn ghost" href="proposal.pdf" download>%s Download PDF</a>' % ICON["dl"]

rank_best_sub = [s for s in ranked if s["z"] == "Suburb"][0]; rank_best_inner = [s for s in ranked if s["z"] != "Suburb"][0]
def hl2(s):
    r = RS.get(s["n"]); la, ln = (r["c"][0][0], r["c"][0][1]) if r and r["c"] and r["s"] != "drop" else (s["la"], s["ln"])
    return '<li><b>%s</b><br><span>Score %.1f &middot; %s pharmacies and %s bars/pubs within %s &middot; ward population %s</span><br>%s</li>' % (
        e(s["n"]), s["score"], e(s["ph"]), e(s["b"]), radius(s["z"]), fmt(s["pop"]), mapl(la, ln, "Best building spot on Google Maps"))
sel_inner = [by_name[n] for _, n in picks_inner if n and n in by_name][:4]
sel_sub = [by_name[n] for _, n in picks_sub if n and n in by_name][:3]

HTML = '''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex, nofollow"><title>Proposal: Retail Pharmacy Location Strategy, Dar es Salaam</title>
<meta name="description" content="Location strategy for a retail pharmacy in Dar es Salaam: %(n_spots)d areas assessed, with building-level candidate sites.">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Playfair+Display:wght@600;700&display=swap" rel="stylesheet">
<style>%(css)s</style></head><body>
<nav class="top"><div class="wrap"><a class="brand" href="#top">Pharmacy Location Strategy</a><div class="links">%(nav)s</div>%(dl)s</div></nav>
<header class="hero" id="top"><div class="cross"></div><div class="wrap">
<div class="kicker">Business proposal &middot; Prepared December 2026</div>
<h1>Retail Pharmacy Location Strategy, Dar es Salaam</h1>
<p class="lede">Where to open a pharmacy in Tanzania's largest city: %(n_spots)d suburban and inner-city areas assessed, each narrowed to building-level frontages with exact coordinates, Google Maps links and satellite checks.</p>
<div class="meta"><div><b>%(n_spots)d areas</b>%(ninner)d inner city, %(nsub)d suburbs</div><div><b>%(n_cands)d candidate buildings</b>ranked per area</div><div><b>Last updated</b>%(updated)s</div></div>
<div class="cta">%(dl)s<a class="btn ghost" href="#summary">Read the proposal</a></div></div></header>

<section class="sec reveal" id="summary"><div class="wrap"><div class="eyebrow">1 &middot; Executive summary</div>
<h2>Where the opportunity is, and what to verify first</h2>
<div class="prose"><p>This proposal sets out where a new retail pharmacy in Dar es Salaam is most likely to find footfall, visibility and room to trade. We assessed %(n_spots)d areas, counting pharmacies and bars or pubs on Google Maps, reading typical and live traffic, judging parking from satellite imagery, and attaching the 2022 census population of each ward. Each area was then narrowed to individual existing buildings on the busiest road frontage (%(n_resited)d of %(n_spots)d areas could be re-sited onto built frontages).</p>
<p>The scoring favours areas with few pharmacies per square kilometre, many bars and pubs (evening footfall) and a large ward population. The score is a screening tool, not a forecast of sales: the picks below also weigh terminals, markets, live traffic, parking and competition.</p></div>
<div class="stats4"><div class="stat"><b>%(n_spots)d</b><span>areas scored</span></div><div class="stat"><b>%(n_cands)d</b><span>candidate buildings re-sited</span></div><div class="stat"><b>%(best_score).1f</b><span>top score: %(best_name)s</span></div><div class="stat"><b>45/25/30</b><span>score weights: pharmacies, bars, population</span></div></div>
<div class="two"><div class="card"><h4>Leading inner-city sites</h4><ul class="hl">%(hl_inner)s</ul></div><div class="card"><h4>Leading suburban sites</h4><ul class="hl">%(hl_sub)s</ul></div></div>
<div class="callout warn">%(i_alert)s<div><b>Verify before committing.</b> Neighbour names come from OpenStreetMap, which is sparse in Dar es Salaam, and Google Maps may undercount small drug shops. Whether any frame is vacant, and its rent, needs a ground visit. %(fn150)s</div></div>
</div></section>

<section class="sec alt reveal" id="objectives"><div class="wrap"><div class="eyebrow">2 &middot; Objectives and scope</div><h2>What this study set out to do</h2>
<div class="grid2">
<div class="card">%(i_target)s<h4>Find high-footfall frontages</h4><p>Locate places near bars, nightlife, markets and transport terminals with a steady flow of people, and with parking.</p></div>
<div class="card">%(i_pin)s<h4>Give exact coordinates</h4><p>Name the specific building frontage, in both the suburbs and the inner city, with a Google Maps link for each point.</p></div>
<div class="card">%(i_pill)s<h4>Spot overlooked areas</h4><p>Include emerging and under-served areas where few pharmacies are mapped, not only the busiest districts.</p></div>
<div class="card">%(i_traffic)s<h4>Test with congestion and parking</h4><p>Support each choice with typical and live traffic, and an assessment of parking for every area.</p></div></div>
<div class="callout" style="margin-top:28px">%(i_scale)s<div><b>Scope note.</b> At the owner's instruction the Pharmacy Council's 150 m spacing rule was ignored when choosing sites, so that the most visible, highest-footfall frontage could be found. The Council may still enforce the rule (see section 7).</div></div>
</div></section>

<section class="sec reveal" id="method"><div class="wrap"><div class="eyebrow">3 &middot; Methodology</div><h2>How the sites were chosen</h2>
<div class="method">
<div class="step">%(i_pin)s<div><h4>Google Maps counts</h4><p>Pharmacies and bars, pubs and night clubs were counted from Google Maps within 2.5 km of each suburban hub and 1 km of each inner-city hub. Search lists cap at 120 results, so capped counts (marked +) are lower bounds.</p></div></div>
<div class="step">%(i_traffic)s<div><h4>Typical and live traffic</h4><p>Typical traffic was read for Monday 08:00, Monday 18:20 and Saturday 12:00, plus live traffic. Typical-traffic tiles often failed to load, so those readings are flagged low confidence. Live snapshots were also taken on Friday 11 December 2026.</p></div></div>
<div class="step">%(i_car)s<div><h4>Parking from satellite</h4><p>Parking was judged from satellite imagery at zoom 18 and rated Low, Low-Medium, Medium or High.</p></div></div>
<div class="step">%(i_layers)s<div><h4>OpenStreetMap building re-siting</h4><p>Each area's point was moved onto existing buildings: footprints within 25 m of a main road (45 m on wide trunk roads, 12 m of a minor road where no main road is mapped), at least 40 m apart, ranked by road class, named businesses nearby, frame-row clustering, parking, fuel or market nearby, and closeness to the busiest node. Each point was checked on Esri World Imagery (zoom 19).</p></div></div>
<div class="step">%(i_people)s<div><h4>Scoring</h4><p>Score out of 100 = 45 points for few pharmacies per km&sup2;, 25 for bars and pubs per km&sup2;, and 30 for 2022 census ward population. Each is a percentile across all %(n_spots)d areas. Parking and traffic are shown but not scored.</p>
<div class="weights"><div style="flex:45;background:#0b4f4a">Pharmacy gap 45</div><div style="flex:25;background:#e0912f">Bars 25</div><div style="flex:30;background:#127a6c">Population 30</div></div></div></div>
</div></div></section>

<section class="sec alt reveal" id="market"><div class="wrap"><div class="eyebrow">4 &middot; Market overview</div><h2>Demand, licensing and cost context</h2>
<div class="grid2"><div class="card">%(i_people)s<h4>Market and demand</h4>%(market)s</div><div class="card">%(i_scale)s<h4>Licensing</h4>%(licensing)s</div></div>
<div class="card" style="margin-top:18px">%(i_alert)s<h4>Costs and risks</h4>%(costs)s</div></div></section>

<section class="sec reveal" id="sites"><div class="wrap"><div class="eyebrow">5 &middot; Recommended sites</div><h2>Site profiles</h2>
<div class="prose"><p>Each profile gives the area's evidence and its top three building spots. Candidates are separate built frontages on the road, each at least 40 m from the next. Coordinates link to Google Maps.</p></div>
%(profiles)s
%(extras_block)s
</div></section>

<section class="sec alt reveal" id="ranking"><div class="wrap"><div class="eyebrow">6 &middot; Ranking of all areas</div><h2>All %(n_spots)d areas at a glance</h2>
<div class="prose"><p>Suburb counts are within 2.5 km of the hub, inner-city counts within 1 km. + marks a lower bound. Nearest pharmacy is measured to the site.</p></div>
%(rank_table)s
<p class="note" style="margin-top:12px">%(fn150)s</p></div></section>

<section class="sec reveal" id="risks"><div class="wrap"><div class="eyebrow">7 &middot; Risks and caveats</div><h2>What could change the answer</h2>
<div class="callout warn">%(i_scale)s<div><b>150 m Pharmacy Council rule.</b> %(fn150)s Check licence eligibility for any chosen frontage with the Council and the TMDA before signing a lease.</div></div>
<div class="card">%(caveats)s</div></div></section>

<section class="sec alt reveal" id="next"><div class="wrap"><div class="eyebrow">8 &middot; Next steps</div><h2>From shortlist to signed lease</h2>
<ol class="steps">
<li><b>Visit the top spots.</b> Count people passing at morning, midday and evening peaks, and check which frames are vacant and at what rent.</li>
<li><b>Verify competition on the ground.</b> Google Maps misses many small drug shops (Duka la Dawa Muhimu); confirm real competition, opening hours, prices and stock, especially at gap spots such as Mtoni Mtongani and Tabata Relini.</li>
<li><b>Map clinics and hospitals.</b> Prescriptions are a pharmacy's biggest earner, so nearby dispensaries, health centres and hospitals should be mapped for each shortlisted site.</li>
<li><b>Check licensing.</b> Confirm Pharmacy Council and TMDA conditions, including the 150 m rule, for the exact frontage.</li>
<li><b>Review planned changes.</b> Planned BRT expansion, roadworks and flood zones can make or break a location over two to three years.</li>
<li><b>Plan insurance accreditation.</b> NHIF and private insurers bring steady prescription sales, but only once the pharmacy is accredited.</li></ol></div></section>

<section class="sec reveal" id="appendix"><div class="wrap"><div class="eyebrow">Appendix A</div><h2>Full candidate list</h2>
<div class="prose"><p>Up to 8 candidate buildings per area, ranked. Neighbour names are only what OpenStreetMap has tagged; a verdict of no named business does not mean the frontage has no shops. Open an area to see its list.</p></div>%(app)s</div></section>

<section class="sec alt reveal" id="traffic-app"><div class="wrap"><div class="eyebrow">Appendix B</div><h2>Live traffic evidence</h2>
<div class="callout">%(i_moon)s<div><b>Night readings first, peak-hour snapshots after.</b> Timed readings were taken at night: about 20:30 to 22:40 EAT on Thursday 10 Dec 2026 for the earlier spots, and from 23:44 EAT Thursday to 00:30 EAT Friday 11 Dec for the eight newer inner-city spots. None are rush-hour conditions. Friday 11 Dec snapshots follow below.</div></div>
%(snaps)s
<details class="acc"><summary><span>Night-time readings, 10&ndash;11 Dec 2026</span><em>%(nlive)d spots</em></summary><div class="tbl-wrap"><table class="simple"><thead><tr><th>Time (EAT)</th><th>Area</th><th>Live reading near the site</th></tr></thead><tbody>%(live_rows)s</tbody></table></div><p class="note">Readings marked time not recorded come from earlier traffic runs; the live reading was noted without a clock time. No live reading was taken at Kariakoo.</p></details></div></section>
%(checklist)s
<section class="sec reveal" id="sources"><div class="wrap"><div class="eyebrow">Sources</div><h2>Data sources</h2><div class="cards-l">%(src)s</div>
<p class="note" style="margin-top:20px">Also used: Google Maps (counts, traffic, parking), OpenStreetMap building footprints via Overpass, and Esri World Imagery for satellite crops.</p></div></section>
<footer class=""><div class="wrap"><div>Retail Pharmacy Location Strategy, Dar es Salaam &middot; Prepared December 2026 &middot; Last updated %(updated)s</div>
<div style="margin-top:8px">%(fn150)s This is a screening study, not a guarantee of sales or profit. <a class="pdflink" href="proposal.pdf" download>Download PDF</a></div></div></footer>
<script>%(js)s</script></body></html>'''

def blist(items): return '<ul class="clean">%s</ul>' % "".join("<li>%s</li>" % linkify(x) for x in items)
ctx = dict(
    css=CSS, js=JS, nav=nav, dl=DL, n_spots=n_spots, ninner=len(inner), nsub=len(suburbs), n_cands=n_cands, n_resited=n_resited, updated=updated,
    best_score=best["score"], best_name=e(best["n"]), hl_inner="".join(hl2(s) for s in sel_inner), hl_sub="".join(hl2(s) for s in sel_sub),
    fn150=e(footnote_150), market=blist(market), licensing=blist(licensing), costs=blist(costs), caveats=blist(caveats),
    profiles=profiles_html, extras_block=('<h3 class="grp">Other notes from the shortlist</h3><ul class="extras">%s</ul>' % extras_html) if extras_html else "",
    rank_table=rank_table, app=app, snaps=snap_html, live_rows=live_rows, nlive=len(live) + len(untimed), checklist=checklist_html, src=src_cards,
    **{"i_" + k: ic(k) for k in ICON})
out = HTML % ctx
for bad in ("/workspace", "sites-resited", "research box", "techoffice", "@gmail"):
    assert bad not in out, bad
open(os.path.join(HERE, "index.html"), "w", encoding="utf-8").write(out)
print("index.html written: %d bytes, %d areas, %d candidates" % (len(out), n_spots, n_cands))

# ---------------------------------------------------------------- PDF
if "--no-pdf" not in sys.argv:
    chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
    pdf = os.path.join(HERE, "proposal.pdf")
    if chrome:
        subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
                        "--virtual-time-budget=15000", "--print-to-pdf=" + pdf, "file://" + os.path.join(HERE, "index.html")],
                       check=True, capture_output=True, timeout=180)
        try:
            import pypdfium2 as pdfium
            print("proposal.pdf: %d pages, %d KB" % (len(pdfium.PdfDocument(pdf)), os.path.getsize(pdf) // 1024))
        except Exception: print("proposal.pdf written")
    else:
        print("No Chromium found; PDF not generated")
