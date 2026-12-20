#!/usr/bin/env python3
"""Write the shelf page, "Main idea": every concept map in a folder as a book on a shelf.

    python3 shelf.py MAPS_DIR

build.py calls this after every build, so you rarely need to run it yourself.
Each tile shows the source's title, author, year and its central idea (the root), and opens
to the fundamentals (the root's parts). The page also searches every idea in every map and
links straight to it, filters by theme, and shows how much of each map the reader has opened
(read from the same localStorage the map pages write).

Optional top-level fields in map.json that the shelf uses:
  "year": "1989"                                   shown under the title
  "themes": ["Mind and consciousness", ...]         first one is the main theme
  "kind": "paper"                                   puts it under Research papers ("article"/"essay": Essays and blogs)
  "venue": "JMIR Mental Health"                     shown on a paper's cover
  "sub": "Indian origins"                           a subcategory row inside its theme
"""
import html, json, os, re, sys
from pathlib import Path

THEMES = [  # name, colour (light), colour (dark)
    ("Mind and consciousness", "#7a4f9a", "#b391d1"),
    ("Psychedelics and plants", "#2f8a83", "#66c2b9"),
    ("Learning and memory", "#2f6f9f", "#6aa7d6"),
    ("Science and thinking", "#3d5a80", "#8fa9cf"),
    ("Politics and power", "#6f3b4f", "#cf8ba3"),
    ("Design and products", "#c0582c", "#e8875a"),
    ("Work and building companies", "#8a6a1f", "#d9b04a"),
    ("Story, art and craft", "#b5476b", "#e07e9c"),
    ("Love, desire and persuasion", "#a33b3b", "#e07a72"),
    ("Mental health and therapy", "#2f7a8c", "#6fb8c8"),
    ("Body and health", "#4f7a3a", "#93c47d"),
    ("Technology and society", "#5b554b", "#b7ad9e"),
    ("Space and engineering", "#3b3f8f", "#9ea3e6"),
    ("Humans and cultures", "#7d5a3c", "#c9a07a"),
]
PAPER_KINDS = {"paper"}             # shown under "Research papers"
ESSAY_KINDS = {"article", "essay"}  # shown under "Essays and blogs"; everything else sits on the book shelf
OTHER = ("Other", "#8c8478", "#857c6f")


def walk_ids(tree):
    """Yield (node, id, depth) with the same ids the map page gives each idea (its #link)."""
    used = set()

    def rec(node, depth):
        s = re.sub(r"[^a-z0-9]+", "-", node.get("t", "").lower()).strip("-")[:48]
        i, n = s, 2
        while i in used:
            i, n = f"{s}-{n}", n + 1
        used.add(i)
        yield node, i, depth
        for ch in node.get("c", []) or []:
            yield from rec(ch, depth + 1)
        if node.get("backstory"):
            yield from rec(node["backstory"], depth + 1)

    yield from rec(tree, 0)


def byline(m):
    if m.get("author"):
        return m["author"]
    return "; ".join(s.get("label", "") for s in m.get("sources", []) if s.get("label"))


def entry(slug, m):
    tree = m["tree"]
    ideas = list(walk_ids(tree))
    parts = [c for c in tree.get("c", []) if c.get("k") != "context"]
    themes = [t for t in (m.get("themes") or []) if any(t == x[0] for x in THEMES)] or [OTHER[0]]
    return {
        "s": slug, "t": m["title"], "a": byline(m), "y": str(m.get("year", "") or ""),
        "th": themes, "k": "paper" if m.get("kind") in PAPER_KINDS else "essay" if m.get("kind") in ESSAY_KINDS else "book", "v": m.get("venue", ""), "sb": m.get("sub", ""),
        "r": tree["t"], "rl": tree.get("l", ""),
        "p": [[c["t"], 1 if c.get("k") == "join" else 0] for c in parts],
        "n": len(ideas), "d": max(d for _, _, d in ideas),
    }


def search_rows(m):
    """[id, title, line, depth] for every idea: the shelf's search.json, loaded only when someone searches."""
    return [[i, n.get("t", ""), n.get("l", ""), d] for n, i, d in walk_ids(m["tree"])]


def write_shelf(root):
    root = Path(root)
    maps, index = [], {}
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        f = d / "map.json" if (d / "map.json").exists() else d / "book.json"
        if f.exists() and (d / "index.html").exists():
            try:
                m = json.loads(f.read_text())
                maps.append(entry(d.name, m))
                index[d.name] = search_rows(m)
            except (ValueError, KeyError):
                continue  # a map being written right now; the next build picks it up
    data = json.dumps(maps, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    themes = json.dumps([list(t) for t in THEMES + [OTHER]], ensure_ascii=False)
    page = PAGE.replace("/*__MAPS__*/[]", data, 1).replace("/*__THEMES__*/[]", themes, 1)
    st = root / f".search.json.{os.getpid()}.tmp"
    st.write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")))
    st.replace(root / "search.json")
    tmp = root / f".index.html.{os.getpid()}.tmp"
    tmp.write_text(page)
    tmp.replace(root / "index.html")  # atomic, so a half-written shelf is never served
    return len(maps)


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Main idea</title>
<meta name="description" content="Every book wants to give you one main idea. Open it, and zoom in one idea at a time.">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Newsreader:ital,opsz,wght@0,6..72,400;0,6..72,500;0,6..72,600;1,6..72,400;1,6..72,500&family=Inter:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root{--paper:#f6f1e7;--sheet:#fffdf8;--ink:#22201c;--ink-2:#5b554b;--ink-3:#8c8478;--rule:#e3dacb;--accent:#b4532a;
  --serif:"Newsreader",Georgia,serif;--sans:"Inter",system-ui,-apple-system,sans-serif}
@media (prefers-color-scheme: dark){:root{--paper:#191714;--sheet:#221f1b;--ink:#ede6da;--ink-2:#b7ad9e;--ink-3:#857c6f;--rule:#36312a;--accent:#e08a5f}}
*{box-sizing:border-box}
html,body{margin:0}
body{background:var(--paper);color:var(--ink);font-family:var(--sans);font-size:16px;line-height:1.5;-webkit-font-smoothing:antialiased}
a{color:inherit;text-decoration:none}
button{font:inherit;color:inherit;cursor:pointer}
.wrap{max-width:1240px;margin:0 auto;padding:0 28px}

/* header */
header{padding:64px 0 8px}
header h1{font-family:var(--serif);font-weight:500;font-size:clamp(46px,7vw,80px);line-height:1;letter-spacing:-.02em;margin:0}
header h1 em{font-style:italic;color:var(--accent)}
header p{font-family:var(--serif);font-size:clamp(19px,2.2vw,22px);color:var(--ink-2);max-width:40ch;margin:14px 0 0;line-height:1.38}

/* search + filter */
.controls{position:sticky;top:0;z-index:10;background:color-mix(in srgb,var(--paper) 92%,transparent);backdrop-filter:blur(10px);padding:18px 0 14px;border-bottom:1px solid transparent}
.controls.stuck{border-bottom-color:var(--rule)}
.row{display:flex;gap:10px;align-items:center}
.search{flex:1;position:relative}
.search input{width:100%;font:inherit;font-size:16px;background:var(--sheet);color:var(--ink);border:1px solid var(--rule);border-radius:12px;padding:12px 16px 12px 42px;outline:none;transition:border-color .15s,box-shadow .15s}
.search input:focus{border-color:var(--ink-3);box-shadow:0 0 0 4px color-mix(in srgb,var(--ink) 6%,transparent)}
.search svg{position:absolute;left:14px;top:50%;transform:translateY(-50%);color:var(--ink-3)}
.filter{display:flex;align-items:center;gap:8px;border:1px solid var(--rule);background:var(--sheet);border-radius:12px;padding:12px 16px;font-size:14px;font-weight:500;white-space:nowrap;transition:border-color .15s}
.filter:hover{border-color:var(--ink-3)}
.filter.on{background:var(--ink);border-color:var(--ink);color:var(--paper)}
.filter i{width:8px;height:8px;border-radius:50%;background:var(--c,transparent);display:none}
.filter.set i{display:block}
.chips{display:none;flex-wrap:wrap;gap:6px;margin-top:12px}
.chips.open{display:flex}
.chip{display:inline-flex;align-items:center;gap:7px;border:1px solid var(--rule);background:transparent;border-radius:999px;padding:6px 12px;font-size:13px;color:var(--ink-2);white-space:nowrap;transition:all .15s}
.chip i{width:8px;height:8px;border-radius:50%;background:var(--c)}
.chip:hover{border-color:var(--ink-3);color:var(--ink)}
.chip.on{background:var(--ink);border-color:var(--ink);color:var(--paper)}

/* shelves */
main{padding:8px 0 100px}
section{margin-top:40px}
section h2{font-family:var(--serif);font-weight:500;font-size:26px;letter-spacing:-.01em;margin:0 0 4px}
.shelf{display:grid;grid-auto-flow:column;grid-auto-columns:212px;gap:28px;overflow-x:auto;scroll-snap-type:x mandatory;padding:18px 28px 26px;margin:0 -28px;scrollbar-width:none;scroll-padding:0 28px}
.shelf::-webkit-scrollbar{display:none}
.filtered .shelf{grid-auto-flow:row;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));grid-auto-columns:auto;overflow:visible;row-gap:44px}

/* a book */
.book{scroll-snap-align:start;display:flex;flex-direction:column;animation:in .5s cubic-bezier(.2,.8,.2,1) both;animation-delay:calc(var(--i) * 15ms)}
@keyframes in{from{opacity:0;transform:translateY(10px)}}
.cover{position:relative;aspect-ratio:2/3;border-radius:3px 8px 8px 3px;overflow:hidden;padding:22px 18px 18px 24px;display:flex;flex-direction:column;color:#fff;
  background:radial-gradient(120% 80% at var(--gx) 0%,rgba(255,255,255,.22),transparent 60%),linear-gradient(160deg,var(--c),var(--c2));
  box-shadow:0 1px 1px rgba(0,0,0,.08),0 10px 22px -6px rgba(40,25,5,.35),0 24px 40px -18px rgba(40,25,5,.4);transition:transform .3s cubic-bezier(.2,.8,.2,1),box-shadow .3s}
.cover::before{content:"";position:absolute;inset:0 auto 0 0;width:9px;background:linear-gradient(90deg,rgba(0,0,0,.28),rgba(255,255,255,.18) 55%,rgba(0,0,0,.08))}
.cover::after{content:"";position:absolute;inset:0;background:var(--mark);opacity:.16;pointer-events:none}
.book:hover .cover,.book:focus-visible .cover{transform:translateY(-6px) rotate(-.4deg);box-shadow:0 1px 1px rgba(0,0,0,.08),0 18px 30px -8px rgba(40,25,5,.42),0 34px 54px -20px rgba(40,25,5,.45)}
.book:focus-visible{outline:none}
.cover h3{position:relative;z-index:1;font-family:var(--serif);font-weight:600;font-size:var(--fs);line-height:1.06;letter-spacing:-.01em;margin:0;text-wrap:balance;text-shadow:0 1px 12px rgba(0,0,0,.12)}
.cover .au em{display:block;font-style:normal;font-weight:500;letter-spacing:.04em;opacity:.75;margin-top:3px}
.cover .au{position:relative;z-index:1;margin-top:auto;font-size:11.5px;font-weight:600;letter-spacing:.09em;text-transform:uppercase;opacity:.92}
.cover .meter{position:absolute;left:9px;right:0;bottom:0;height:4px;background:rgba(0,0,0,.18)}
.cover .meter i{display:block;height:100%;width:var(--p);background:rgba(255,255,255,.85)}
.meta{padding:4px 2px 0}
.meta .t{font-weight:600;font-size:15px;line-height:1.3}
.meta .a{font-size:13px;color:var(--ink-3);margin-top:1px}
.mi{margin-top:12px;font-family:var(--serif);font-style:italic;font-size:18px;line-height:1.28;color:var(--ink);text-wrap:pretty}
.mi small{display:block;font:600 10.5px var(--sans);font-style:normal;letter-spacing:.1em;text-transform:uppercase;color:var(--c);margin-bottom:4px}
.parts{list-style:none;margin:10px 0 0;padding:0;display:grid;gap:5px}
.parts li{display:flex;gap:8px;align-items:baseline;font-size:13px;line-height:1.35;color:var(--ink-2)}
.parts li b{flex:none;width:6px;height:6px;border-radius:50%;background:var(--l);transform:translateY(-1px)}
.parts li.more{color:var(--ink-3)}
.parts li.more b{background:none;border:1px solid var(--ink-3)}

/* a paper: a white sheet with a coloured band, not a bound cover */
.paper .cover{background:var(--sheet);color:var(--ink);border-radius:4px;padding:0;border:1px solid var(--rule)}
.paper .cover::before{position:static;display:block;width:auto;height:30%;background:radial-gradient(120% 120% at var(--gx) 0%,rgba(255,255,255,.25),transparent 60%),linear-gradient(160deg,var(--c),var(--c2))}
.paper .cover::after{inset:0 0 70% 0;opacity:.18}
.paper .cover h3{font-size:calc(var(--fs) - 4px);padding:16px 16px 0;text-shadow:none;font-weight:500}
.paper .cover .au{padding:0 16px 16px;opacity:1;color:var(--ink-3);font-size:10.5px;letter-spacing:.07em}
.paper .cover .au em{opacity:1}
.paper .cover .tag{position:absolute;top:12px;left:14px;font:600 10px var(--sans);letter-spacing:.12em;text-transform:uppercase;color:#fff;opacity:.9}
.paper .cover .meter{left:0;background:color-mix(in srgb,var(--ink) 10%,transparent)}
.paper .cover .meter i{background:var(--c)}
.kinds{display:flex;gap:4px;padding:3px;border:1px solid var(--rule);border-radius:999px;width:max-content;margin-bottom:10px;background:var(--sheet)}
.kinds button{border:0;background:none;border-radius:999px;padding:6px 14px;font-size:13px;font-weight:500;color:var(--ink-2)}
.kinds button.on{background:var(--ink);color:var(--paper)}
.chips .kinds{flex-basis:100%}
section h2 a{font:500 14px var(--sans);color:var(--ink-3);margin-left:10px;text-decoration:underline;text-underline-offset:2px}
h4.sub{font:600 11px var(--sans);letter-spacing:.12em;text-transform:uppercase;color:var(--ink-3);margin:22px 0 -6px}
section h2 small{font:400 14px var(--sans);color:var(--ink-3);margin-left:10px}

/* search results */
#results{display:none}
.searching #results{display:block}
.searching #shelf{display:none}
.res-book{margin-top:28px}
.res-book h3{display:flex;align-items:baseline;gap:10px;font-family:var(--serif);font-weight:500;font-size:21px;margin:0 0 8px}
.res-book h3 i{width:8px;height:8px;border-radius:50%;background:var(--c);flex:none;transform:translateY(-2px)}
.res-book h3 small{font:13px var(--sans);color:var(--ink-3)}
.hit{display:block;background:var(--sheet);border:1px solid var(--rule);border-radius:12px;padding:12px 16px;margin-bottom:8px;transition:border-color .15s,transform .15s}
.hit:hover{border-color:var(--ink-3);transform:translateX(2px)}
.hit b{display:block;font-family:var(--serif);font-weight:500;font-size:18px;line-height:1.25}
.hit span{display:block;font-size:14px;color:var(--ink-2);margin-top:2px}
.hit mark{background:color-mix(in srgb,var(--accent) 22%,transparent);color:inherit;border-radius:3px;padding:0 1px}
.hit .lvl{font-size:11px;color:var(--ink-3);letter-spacing:.06em;text-transform:uppercase;margin-top:6px}
.empty{color:var(--ink-3);font-family:var(--serif);font-size:20px;padding:40px 0}

footer{border-top:1px solid var(--rule);padding:28px 0 48px;color:var(--ink-3);font-size:13px}
footer p{max-width:62ch;margin:0}
footer a{text-decoration:underline;text-underline-offset:2px}
@media (max-width:640px){
  .wrap{padding:0 18px} header{padding:40px 0 4px}
  .shelf{grid-auto-columns:188px;gap:20px;padding:14px 18px 22px;margin:0 -18px;scroll-padding:0 18px}
  .filtered .shelf{grid-template-columns:repeat(2,1fr);gap:28px 16px}
  .filter span{display:none}
  section h2{font-size:23px}
}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
</style></head>
<body>
<div class="wrap">
<header>
  <h1>Main <em>idea</em></h1>
  <p>Every book wants to give you one main idea. Open one and zoom in, one idea at a time, down to its fundamentals.</p>
</header>
</div>
<div class="controls" id="controls"><div class="wrap">
  <div class="row">
    <label class="search"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
      <input id="q" type="search" placeholder="Search every idea in every book" autocomplete="off" aria-label="Search ideas"></label>
    <button class="filter" id="filter" aria-expanded="false"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 6h16M7 12h10M10 18h4"/></svg><i></i><span id="flabel">Filter</span></button>
  </div>
  <div class="chips" id="chips"></div>
</div></div>
<div class="wrap">
<main>
  <div id="shelf"></div>
  <div id="results"></div>
</main>
<footer><p>Each map is made by reading the whole book or paper. Quotes are checked word for word against the text; everything else is a plain-language retelling. Your reading progress stays in this browser. <a href="https://github.com/subhash-kashyap/mainidea">Add a book or paper</a>.</p></footer>
</div>
<script>
const MAPS = /*__MAPS__*/[];
const THEMES = /*__THEMES__*/[];
const dark = matchMedia("(prefers-color-scheme: dark)").matches;
const theme_ = name => THEMES.find(x => x[0] === name) || THEMES[THEMES.length - 1];
const colour = name => dark ? theme_(name)[2] : theme_(name)[1];
const LINES = dark ? ["#e8875a","#6aa7d6","#b391d1","#66c2b9","#e07e9c"] : ["#c0582c","#2f6f9f","#7a4f9a","#2f8a83","#b5476b"];
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const $ = s => document.querySelector(s);
const hash = s => { let h = 2166136261; for (const ch of s) h = Math.imul(h ^ ch.charCodeAt(0), 16777619); return h >>> 0; };

function opened(m) {
  try { return Object.keys(JSON.parse(localStorage.getItem("concept-branch-" + m.s)) || {}).length; } catch (e) { return 0; }
}

/* each cover gets its own look from its title: a shade of its theme colour and one of a few quiet marks */
const MARKS = [
  "radial-gradient(circle at 78% 72%,transparent 0 34%,#fff 34% 35%,transparent 35% 46%,#fff 46% 47%,transparent 47%)",
  "repeating-linear-gradient(135deg,#fff 0 1px,transparent 1px 14px)",
  "linear-gradient(#fff,#fff) 24px 62%/calc(100% - 48px) 1px no-repeat,linear-gradient(#fff,#fff) 24px 64.5%/40% 1px no-repeat",
  "radial-gradient(circle at 100% 100%,#fff 0 30%,transparent 30.5%)",
  "repeating-radial-gradient(circle at 0 100%,transparent 0 18px,#fff 18px 19px)",
  "linear-gradient(90deg,transparent 0 62%,#fff 62% 63%,transparent 63%)",
];
function shade(hex, amt) {
  const n = parseInt(hex.slice(1), 16), f = v => Math.max(0, Math.min(255, Math.round(v + amt * 255)));
  return "#" + [f(n >> 16), f(n >> 8 & 255), f(n & 255)].map(v => v.toString(16).padStart(2, "0")).join("");
}

const params = new URLSearchParams(location.search);
let theme = params.get("theme") || "", kind = ["book", "paper", "essay"].includes(params.get("kind")) ? params.get("kind") : "";
const present = THEMES.map(t => t[0]).filter(t => MAPS.some(m => m.k === "book" && m.th[0] === t));
const KINDS = [["", "Everything"], ["book", "Books"], ["paper", "Research papers"], ["essay", "Essays and blogs"]].filter(([k]) => !k || MAPS.some(m => m.k === k));
const KIND_NAME = { book: "Books", paper: "Papers", essay: "Essays" };

function book(m, i) {
  const h = hash(m.s), base = theme_(m.th[0])[1], c = shade(base, ((h % 7) - 3) * 0.025), c2 = shade(base, -0.16 - (h >> 3) % 5 * 0.02);
  const o = Math.min(opened(m), m.n), p = Math.round(100 * o / m.n);
  const len = m.t.length, fs = len > 60 ? 19 : len > 40 ? 22 : len > 24 ? 25 : 29;
  const parts = m.p.filter(x => !x[1]), shown = parts.slice(0, 3), rest = m.p.length - shown.length;
  const paper = m.k !== "book";  /* papers and essays share the sheet look */
  return `<a class="book${paper ? " paper" : ""}" href="${m.s}/" style="--c:${colour(m.th[0])};--i:${i}" aria-label="${esc(m.t)} by ${esc(m.a)}">
    <div class="cover" style="filter:hue-rotate(${(h % 9 - 4) * 6}deg);--c:${c};--c2:${c2};--gx:${20 + h % 60}%;--mark:${MARKS[h % MARKS.length]};--fs:${fs}px">
      ${paper ? `<span class="tag">${m.k === "essay" ? "Essay" : "Paper"}</span>` : ""}<h3>${esc(m.t)}</h3><span class="au">${esc(paper ? short(m.a) : m.a)}${m.y || m.v ? `<em>${esc([paper ? m.v : "", m.y].filter(Boolean).join(", "))}</em>` : ""}</span>
      ${o ? `<span class="meter" title="${o} of ${m.n} ideas opened" style="--p:${p}%"><i></i></span>` : ""}
    </div>
    <div class="meta">
      <p class="mi"><small>Main idea</small>${esc(m.r)}</p>
      <ul class="parts">${shown.map(([t], k) => `<li style="--l:${LINES[k % 5]}"><b></b>${esc(t)}</li>`).join("")}${rest > 0 ? `<li class="more"><b></b>+${rest} more</li>` : ""}</ul>
    </div>
  </a>`;
}

/* a long author list on a paper cover becomes "First author and others" */
const short = a => { const p = String(a).split(/,|;| and /).map(x => x.trim()).filter(Boolean); return p.length > 2 ? p[0] + " and others" : a; };
const inKind = m => !kind || m.k === kind;
function shelf() {
  document.body.classList.toggle("filtered", !!theme);
  let i = 0;
  const books = ms => `<div class="shelf">${ms.sort((a, b) => a.t.localeCompare(b.t)).map(m => book(m, i++)).join("")}</div>`;
  const row = (title, ms, extra = "") => {
    if (!ms.length) return "";
    const subs = [...new Set(ms.map(m => m.sb).filter(Boolean))];
    if (!subs.length || extra) return `<section><h2>${esc(title)}${extra}</h2>${books(ms)}</section>`;
    /* subcategories: one row each, and the rest after them */
    const rest = ms.filter(m => !m.sb);
    return `<section><h2>${esc(title)}<small>${ms.length}</small></h2>` + subs.map(sb => `<h4 class="sub">${esc(sb)}</h4>${books(ms.filter(m => m.sb === sb))}`).join("") +
      (rest.length ? `<h4 class="sub">More</h4>${books(rest)}` : "") + `</section>`;
  };
  if (theme) { $("#shelf").innerHTML = row(theme, MAPS.filter(m => inKind(m) && m.th.includes(theme))); return; }
  if (kind) {  /* one kind: a row per theme, so papers get their own subcategories */
    $("#shelf").innerHTML = THEMES.map(t => t[0]).map(t => row(t, MAPS.filter(m => inKind(m) && m.th[0] === t))).join("");
    return;
  }
  /* everything: one row each for papers and essays (newest first), then the books by theme */
  const latest = k => MAPS.filter(m => m.k === k).sort((a, b) => (b.y || "").localeCompare(a.y || "")).slice(0, 24);
  const top = (k, name) => { const ms = latest(k); return ms.length ? `<section><h2>${name}<a href="?kind=${k}" data-kind="${k}">See all ${MAPS.filter(m => m.k === k).length} by topic</a></h2><div class="shelf">${ms.map(m => book(m, i++)).join("")}</div></section>` : ""; };
  $("#shelf").innerHTML = top("paper", "Research papers") + top("essay", "Essays and blogs") +
    present.map(t => row(t, MAPS.filter(m => m.k === "book" && m.th[0] === t))).join("");
}

/* filter: the categories stay tucked away until asked for */
function chips() {
  const here = THEMES.map(t => t[0]).filter(t => MAPS.some(m => inKind(m) && m.th.includes(t)));
  $("#chips").innerHTML = (KINDS.length > 2 ? `<div class="kinds">${KINDS.map(([k, n]) => `<button class="${kind === k ? "on" : ""}" data-kind="${k}">${n}</button>`).join("")}</div>` : "") +
    `<button class="chip ${theme ? "" : "on"}" data-t="">All</button>` +
    here.map(t => `<button class="chip ${theme === t ? "on" : ""}" data-t="${esc(t)}" style="--c:${colour(t)}"><i></i>${esc(t)}</button>`).join("");
  const f = $("#filter");
  f.classList.toggle("set", !!theme); f.style.setProperty("--c", theme ? colour(theme) : "transparent");
  $("#flabel").textContent = [KIND_NAME[kind] || "", theme].filter(Boolean).join(": ") || "Filter";
}
function setUrl() {
  const p = new URLSearchParams(); if (kind) p.set("kind", kind); if (theme) p.set("theme", theme);
  history.replaceState(null, "", p.size ? "?" + p : location.pathname);
}
function setKind(k) {
  kind = k;
  if (theme && !MAPS.some(m => inKind(m) && m.th.includes(theme))) theme = "";
  chips(); shelf(); setUrl(); scrollTo({ top: 0 });
  if ($("#q").value) search();
}
$("#shelf").addEventListener("click", e => { const a = e.target.closest("[data-kind]"); if (a) { e.preventDefault(); setKind(a.dataset.kind); } });
$("#filter").addEventListener("click", () => {
  const open = $("#chips").classList.toggle("open");
  $("#filter").classList.toggle("on", open); $("#filter").setAttribute("aria-expanded", open);
});
$("#chips").addEventListener("click", e => {
  const k = e.target.closest("[data-kind]"); if (k) { setKind(k.dataset.kind); $("#chips").classList.add("open"); return; }
  const b = e.target.closest(".chip"); if (!b) return;
  theme = b.dataset.t; chips(); shelf();
  $("#chips").classList.remove("open"); $("#filter").classList.remove("on"); $("#filter").setAttribute("aria-expanded", false);
  setUrl();
  if ($("#q").value) { $("#q").value = ""; search(); }
});

/* search every idea */
const norm = s => s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
/* every idea's title and line live in search.json, fetched the first time someone searches,
   so the shelf itself stays small however many books there are */
let INDEX = MAPS.map(m => ({ m, id: "", t: m.t, l: m.a, d: -1, h: norm(m.t + " " + m.a), ht: norm(m.t) })), loading = null;
function loadIndex() {
  return loading || (loading = fetch("search.json").then(r => r.json()).then(all => {
    INDEX = INDEX.concat(MAPS.flatMap(m => (all[m.s] || []).map(([id, t, l, d]) => ({ m, id, t, l, d, h: norm(t + " " + l), ht: norm(t) }))));
    if ($("#q").value.trim()) search();
  }).catch(() => {}));
}
$("#q").addEventListener("focus", loadIndex);
const mark = (s, words) => { let h = esc(s); words.forEach(w => { if (w.length > 1) h = h.replace(new RegExp("(" + w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + ")", "ig"), "<mark>$1</mark>"); }); return h; };
function search() {
  const q = norm($("#q").value.trim());
  document.body.classList.toggle("searching", !!q);
  if (!q) return;
  const words = q.split(/\s+/).filter(Boolean);
  const hits = INDEX.filter(x => inKind(x.m) && (!theme || x.m.th.includes(theme)) && words.every(w => x.h.includes(w)))
    .map(x => ({ ...x, score: words.filter(w => x.ht.includes(w)).length * 3 - x.d * 0.2 + (x.d < 0 ? 10 : 0) }))
    .sort((a, b) => b.score - a.score);
  if (!hits.length) { $("#results").innerHTML = `<p class="empty">No idea matches “${esc($("#q").value)}” yet.</p>`; return; }
  const by = new Map();
  hits.forEach(h => { if (!by.has(h.m)) by.set(h.m, []); by.get(h.m).push(h); });
  $("#results").innerHTML = `<p style="color:var(--ink-3);font-size:14px;margin:8px 0 0">${hits.length} ${hits.length === 1 ? "idea" : "ideas"} in ${by.size} ${by.size === 1 ? "source" : "sources"}</p>` +
    [...by].slice(0, 30).map(([m, hs]) => `<div class="res-book" style="--c:${colour(m.th[0])}"><h3><i></i><a href="${m.s}/">${esc(m.t)}</a> <small>${esc(m.a)}</small></h3>` +
      hs.slice(0, 6).map(h => `<a class="hit" href="${m.s}/${h.id ? "#" + h.id : ""}"><b>${mark(h.t, words)}</b>${h.l ? `<span>${mark(h.l, words)}</span>` : ""}<div class="lvl">${h.d < 0 ? (m.k === "paper" ? "The whole paper" : m.k === "essay" ? "The whole essay" : "The whole book") : h.d === 0 ? "Main idea" : "Level " + h.d}</div></a>`).join("") +
      (hs.length > 6 ? `<p style="color:var(--ink-3);font-size:13px;margin:4px 0 0">and ${hs.length - 6} more in this book</p>` : "") + `</div>`).join("");
}
let timer;
$("#q").addEventListener("input", () => { loadIndex(); clearTimeout(timer); timer = setTimeout(search, 80); });
addEventListener("keydown", e => {
  if (e.key === "/" && document.activeElement !== $("#q")) { e.preventDefault(); $("#q").focus(); }
  if (e.key === "Escape" && document.activeElement === $("#q")) { $("#q").value = ""; search(); $("#q").blur(); }
});
const ctl = $("#controls");
new IntersectionObserver(([e]) => ctl.classList.toggle("stuck", e.intersectionRatio < 1), { threshold: [1], rootMargin: "-1px 0px 0px 0px" }).observe(ctl);
addEventListener("pageshow", e => { if (e.persisted) location.reload(); });  // fresh progress after coming back from a map

chips(); shelf();
</script>
</body></html>
"""

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(f"shelf: {write_shelf(sys.argv[1])} map(s) in {Path(sys.argv[1]) / 'index.html'}")
