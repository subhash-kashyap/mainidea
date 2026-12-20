#!/usr/bin/env python3
"""Concept-branch a source through the Claude API instead of a Claude Code session.

    python api_branch.py --source DIR --slug SLUG --maps MAPS_DIR [--model opus|sonnet] [--limit 100]

DIR holds source.txt and plain.txt from get_text.py. The model reads the whole source in one
request (1M-token context), writes the tree as JSON, and the same checks build.py runs (shape and
word-for-word quotes, plus the house rules below) go back to it until it passes. The book is
prompt-cached, so the fix-up turns cost little. Then build.py writes maps/<slug>/index.html.

Spending is capped. Every call's real cost (from the API's usage numbers) goes into a ledger,
.spend.json at the project root, and a call that could take the total past --limit (US dollars)
is refused before it is sent. The key comes from ANT_API_KEY (or ANTHROPIC_API_KEY) in .env at the project root
(or the environment). It is never printed.

Several books at once:  python api_branch.py --batch items.json --maps MAPS_DIR --workers 4
where items.json is a list of {"slug": ..., "dir": ...}.
"""
import argparse, json, os, re, sys, threading, time, traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import anthropic

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build  # noqa: E402  (check_shape, check_quotes, walk)
from shelf import THEMES  # noqa: E402

MODELS = {
    # id, $ per million: input, output, cache read, cache write (5 minute)
    "opus": ("claude-opus-5-5", 4.00, 20.00, 0.20, 5.00),
    "sonnet": ("claude-sonnet-5-5", 2.00, 10.00, 0.10, 2.50),
}
MAX_OUT = 64000
MAX_INPUT = 900_000   # leave room in the 1M context for the reply and the fix-up turns
ROUNDS = 3            # fix-up turns after the first answer
LONG = 150_000        # above this many tokens, cache the source for an hour: a long first answer can outlast the 5-minute cache
THEME_NAMES = [t[0] for t in THEMES]


# ---------------------------------------------------------------- key and ledger

def load_key(root):
    env = root / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)", line)
            if m and m.group(1) in ("ANT_API_KEY", "ANTHROPIC_API_KEY", "CLAUDE_API_KEY", "API_KEY"):
                v = m.group(2).strip().strip('"').strip("'")
                if v:
                    return v
    if os.environ.get("ANTHROPIC_API_KEY"):
        return os.environ["ANTHROPIC_API_KEY"]
    sys.exit(f"No API key: put ANT_API_KEY=sk-ant-... in {env}")


class Ledger:
    """Real spend, persisted, with a hard cap. Safe across threads and across processes:
    every read and write happens under a file lock and re-reads the file first."""

    def __init__(self, path, limit):
        self.path, self.lock = path, threading.Lock()
        self.lockfile = path.with_suffix(".lock")
        self.limit = limit
        self.reserved = 0.0   # this process's in-flight worst cases

    def _locked(self):
        import fcntl
        f = open(self.lockfile, "w")
        fcntl.flock(f, fcntl.LOCK_EX)
        return f

    def _read(self):
        return json.loads(self.path.read_text()) if self.path.exists() else {"spent": 0.0, "calls": []}

    @property
    def spent(self):
        with self.lock:
            f = self._locked()
            try:
                return self._read()["spent"]
            finally:
                f.close()

    def reserve(self, worst):
        with self.lock:
            f = self._locked()
            try:
                if self._read()["spent"] + self.reserved + worst > self.limit:
                    return False
                self.reserved += worst
                return True
            finally:
                f.close()

    def settle(self, worst, cost, note):
        with self.lock:
            f = self._locked()
            try:
                self.reserved -= worst
                data = self._read()
                data["spent"] = round(data["spent"] + cost, 6)
                data["calls"].append({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "usd": round(cost, 4), **note})
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(data, indent=1))
                tmp.replace(self.path)
            finally:
                f.close()


class OverBudget(Exception):
    pass


def cost_of(usage, price):
    _, pin, pout, pread, pwrite = price
    written = usage.cache_creation_input_tokens or 0
    hour = getattr(getattr(usage, "cache_creation", None), "ephemeral_1h_input_tokens", 0) or 0
    return (usage.input_tokens * pin + usage.output_tokens * pout
            + (usage.cache_read_input_tokens or 0) * pread
            + (written - hour) * pwrite + hour * pin * 2) / 1e6  # 1-hour cache writes cost twice the input price


# ---------------------------------------------------------------- prompt

def method_text():
    """The tree-writing rules, taken from SKILL.md so the two never drift apart."""
    s = (HERE / "SKILL.md").read_text()
    a, b = s.index("### 2. Read the whole source"), s.index("### 4. Build and check")
    part = s[a:b]
    part = part.replace("Write `map.json` with a Python script that builds a dict and calls `json.dump(m, f, ensure_ascii=False, indent=1)`, never by hand. Save it to `maps/<slug>/map.json`. ", "")
    return part


SYSTEM = """You turn a source (usually a book) into a concept map: a tree of ideas a reader can zoom into, one idea at a time, from the one central claim down to its fundamentals. You read the whole source, then write the tree. The tree must come from what the author actually argues, not from what the source is usually said to be about.

{method}

House rules, on top of the method:
- Never write the em dash or the middle dot character anywhere (titles, lines, b, e). Use commas and full stops. Inside a quote, write a comma where the original has an em dash; the checker ignores punctuation.
- Quotes: at most one per idea, each under 40 words, copied word for word from the source text you were given, only where the author's own words add something. Retell everything else in plain language. Never invent or reword a quote.
- Drugs and plants: describe ideas, history, science, culture and the author's argument. Never include doses, amounts, preparation, extraction, cultivation or harvesting steps, or how to obtain anything, even if the source does.
- Write for a curious, smart reader who hasn't read the book. Short, concrete, no filler.
- Each idea appears once in the tree. Don't repeat a title or an idea at two places.
- A join the source develops further gets its own parts too, above all the root's join: Dive ends there, so it should go down to bedrock like any other branch.
- If the source isn't really an argument (a memoir, a collection, a how-to, a reference work, a set of rules or jokes), the root is still one claim: what the whole thing shows or teaches. Parts are its main lessons or themes, not its chapters.

Output: reply with exactly one JSON object in a ```json fenced block and nothing after it. Its top-level fields: "slug", "title" (the real title in title case, no publisher or edition), "author", "year" (first publication, as a string; leave it out if unsure), "kind" (book, paper, article, talk or notes), "themes" (1 or 2, from exactly this list, first is the main one: {themes}), "source" ({{"label": "which edition and what page numbers mean"}}), and "tree"."""


def system_prompt():
    return SYSTEM.format(method=method_text(), themes=json.dumps(THEME_NAMES))


def first_turn(source, slug, hour=False):
    cache = {"type": "ephemeral", "ttl": "1h"} if hour else {"type": "ephemeral"}
    return [
        {"type": "text", "text": f"<source>\n{source}\n</source>", "cache_control": cache},
        {"type": "text", "text": f'Read the whole source above, then write its concept map. Use "slug": "{slug}". Page numbers: the text marks "=== page N ===" (PDF index) or "=== section N ===" (EPUB file order); cite a printed page number when the text shows one, otherwise the section, and say which in source.label.'},
    ]


# ---------------------------------------------------------------- checks

DASHES = re.compile("[\u2014\u00b7]")


def fix_dashes(m):
    """Mechanical: the em dash and middle dot become commas (quotes still match; the checker ignores punctuation)."""
    n = 0

    def clean(s):
        nonlocal n
        n += len(DASHES.findall(s))
        s = re.sub(r"\s*\u2014\s*", ", ", s)
        return re.sub(r"\s*\u00b7\s*", ", ", s)

    for node, _ in build.walk(m["tree"]):
        for k in ("t", "l", "b", "e", "q"):
            if isinstance(node.get(k), str):
                node[k] = clean(node[k])
    for k in ("title", "author"):
        if isinstance(m.get(k), str):
            m[k] = clean(m[k])
    return n


def problems(m, plain, kind):
    errs, warns, count = build.check_shape(m)
    out = list(errs)
    for where, part in build.check_quotes(m, plain):
        out.append(f"quote not found word for word: {where}: \u201c{part[:120]}\u201d. Copy the exact words from the source or drop the quote.")
    for node, path in build.walk(m["tree"]):
        if node.get("q") and len(node["q"].split()) > 40:
            out.append(f"quote over 40 words at {' > '.join(path + (node['t'],))}: shorten it with \u2026 cuts or drop it.")
        if len(node.get("t", "")) > 70:
            out.append(f"title too long ({len(node['t'])} chars): {node['t']}")
    th = m.get("themes") or []
    if not th or any(t not in THEME_NAMES for t in th) or len(th) > 2:
        out.append(f"themes must be 1 or 2 items from exactly {THEME_NAMES}")
    low, high = {"book": (60, 120), "paper": (25, 60), "talk": (25, 60)}.get(kind, (15, 120))
    if count and not (low <= count <= high + 10):
        out.append(f"the tree has {count} ideas; aim for {low} to {high} for this kind of source")
    return out, count


def parse_json(text):
    m = re.findall(r"```json\s*(\{.*\})\s*```", text, re.S)
    raw = m[-1] if m else text[text.find("{"): text.rfind("}") + 1]
    return json.loads(raw)


# ---------------------------------------------------------------- one source

def branch_one(client, ledger, model, slug, src_dir, maps_dir, log):
    price = MODELS[model]
    src_dir, out = Path(src_dir), Path(maps_dir) / slug
    source = (src_dir / "source.txt").read_text(errors="ignore")
    plain = (src_dir / "plain.txt").read_text(errors="ignore")
    system = system_prompt()
    messages = [{"role": "user", "content": first_turn(source, slug)}]

    n_in = client.messages.count_tokens(model=price[0], system=system, messages=messages).input_tokens
    if n_in > MAX_INPUT:
        return {"slug": slug, "built": False, "problems": f"source is {n_in:,} tokens, over the {MAX_INPUT:,} limit; needs splitting"}
    log(f"{slug}: {n_in:,} input tokens, {price[0]}")
    hour = n_in > LONG
    if hour:
        messages = [{"role": "user", "content": first_turn(source, slug, hour=True)}]

    m, last, count = None, [], 0
    for rnd in range(ROUNDS + 1):
        # worst case: the whole prompt written to cache plus a full-length reply, plus prior turns
        worst = (n_in + 8000 * rnd) * (price[1] * 2 if hour else price[4]) / 1e6 + MAX_OUT * price[2] / 1e6
        if not ledger.reserve(worst):
            raise OverBudget(f"{slug}: next call could pass the ${ledger.limit:.0f} limit (spent ${ledger.spent:.2f})")
        try:
            with client.beta.messages.stream(
                model=price[0], max_tokens=MAX_OUT, system=system, messages=messages,
                thinking={"type": "adaptive"}, output_config={"effort": "high"},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            ) as stream:
                resp = stream.get_final_message()
        except Exception:
            ledger.settle(worst, 0.0, {"slug": slug, "round": rnd, "error": True})
            raise
        cost = cost_of(resp.usage, price)
        ledger.settle(worst, cost, {"slug": slug, "round": rnd, "model": resp.model,
                                    "in": resp.usage.input_tokens, "out": resp.usage.output_tokens,
                                    "cache_read": resp.usage.cache_read_input_tokens,
                                    "cache_write": resp.usage.cache_creation_input_tokens,
                                    "stop": resp.stop_reason})
        log(f"{slug}: round {rnd} ${cost:.2f} (total ${ledger.spent:.2f}), stop={resp.stop_reason}")
        if resp.stop_reason == "refusal":
            return {"slug": slug, "built": False, "problems": f"refused: {getattr(resp.stop_details, 'category', None)}"}
        text = "".join(b.text for b in resp.content if b.type == "text")
        messages.append({"role": "assistant", "content": resp.content})
        try:
            m = parse_json(text)
            m["slug"] = slug
            fix_dashes(m)
            last, count = problems(m, plain, m.get("kind", "book"))
        except (ValueError, KeyError, TypeError) as e:
            m, last = None, [f"the reply was not one valid JSON object ({e}); reply with the whole map as one ```json block"]
            if resp.stop_reason == "max_tokens":
                last = ["the reply was cut off at the length limit; write a tighter tree (fewer words per idea) as one ```json block"]
        if not last:
            break
        if rnd < ROUNDS:
            messages.append({"role": "user", "content": "The map doesn't pass the checks yet:\n- " + "\n- ".join(last[:60])
                             + "\n\nFix every item and reply with the whole corrected map as one ```json block."})

    if m is None:
        return {"slug": slug, "built": False, "problems": "; ".join(last)}
    # Quotes that still don't match after the fix-up turns are dropped (the method allows it), never reworded.
    dropped = 0
    for node, _ in build.walk(m["tree"]):
        if node.get("q") and build.check_quotes({"tree": {"t": "x", "q": node["q"]}}, plain):
            node.pop("q"), node.pop("p", None)
            dropped += 1
    rest, count = problems(m, plain, m.get("kind", "book"))
    hard = [p for p in rest if not p.startswith(("the tree has", "title too long", "quote over"))]
    out.mkdir(parents=True, exist_ok=True)
    (out / "map.json").write_text(json.dumps(m, ensure_ascii=False, indent=1))
    if hard:
        return {"slug": slug, "built": False, "problems": "; ".join(hard)}
    import subprocess
    r = subprocess.run([sys.executable, str(HERE / "build.py"), str(out / "map.json"), "--out", str(out),
                        "--source", str(src_dir / "plain.txt")], capture_output=True, text=True)
    ok = r.returncode == 0
    return {"slug": slug, "built": ok, "ideas": count, "title": m.get("title"), "root": m["tree"]["t"],
            "parts": [c["t"] for c in m["tree"].get("c", []) if c.get("k") != "context"],
            "dropped_quotes": dropped, "warnings": rest,
            "problems": "" if ok else (r.stdout + r.stderr)[-800:]}


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", help="folder with source.txt and plain.txt")
    ap.add_argument("--slug")
    ap.add_argument("--batch", help="JSON list of {slug, dir}")
    ap.add_argument("--maps", required=True)
    ap.add_argument("--model", choices=sorted(MODELS), default="opus")
    ap.add_argument("--limit", type=float, default=100.0, help="hard cap on total spend in the ledger, in US dollars")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--skip-built", action="store_true", help="skip slugs whose map is already built")
    ap.add_argument("--report", help="write results JSON here")
    a = ap.parse_args()

    root = HERE.parent.parent
    client = anthropic.Anthropic(api_key=load_key(root), max_retries=4, timeout=anthropic.Timeout(600, connect=30))
    ledger = Ledger(root / ".spend.json", a.limit)
    lock = threading.Lock()

    def log(s):
        with lock:
            print(time.strftime("%H:%M:%S"), s, flush=True)

    items = json.loads(Path(a.batch).read_text()) if a.batch else [{"slug": a.slug, "dir": a.source}]
    if a.skip_built:
        items = [i for i in items if not (Path(a.maps) / i["slug"] / "index.html").exists()]
    log(f"{len(items)} source(s); spent so far ${ledger.spent:.2f} of ${a.limit:.2f}")
    stop = threading.Event()

    def run(it):
        if stop.is_set():
            return {"slug": it["slug"], "built": False, "problems": "skipped: budget reached"}
        try:
            r = branch_one(client, ledger, a.model, it["slug"], it["dir"], a.maps, log)
        except OverBudget as e:
            stop.set()
            log(f"STOP: {e}")
            return {"slug": it["slug"], "built": False, "problems": str(e)}
        except Exception as e:
            log(f"{it['slug']}: failed: {e!r}")
            return {"slug": it["slug"], "built": False, "problems": repr(e), "trace": traceback.format_exc()[-1500:]}
        log(f"{it['slug']}: {'built' if r['built'] else 'NOT built'} {r.get('ideas', '')} ideas {r.get('problems', '')[:200]}")
        return r

    with ThreadPoolExecutor(a.workers) as ex:
        results = list(ex.map(run, items))
    if a.report:
        Path(a.report).write_text(json.dumps(results, ensure_ascii=False, indent=1))
    ok = sum(r["built"] for r in results)
    log(f"done: {ok}/{len(results)} built; spent ${ledger.spent:.2f} of ${a.limit:.2f}")


if __name__ == "__main__":
    main()
