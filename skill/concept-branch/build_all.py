#!/usr/bin/env python3
"""Build every map in a folder (each <slug>/map.json) and the Learning tiles shelf.

    python build_all.py maps            # build in place
    python build_all.py maps --site _site   # copy pages and pictures to a folder to publish

Quotes are not rechecked here (that needs each book's text, which never goes in the repo);
api_branch.py and build.py --source check them before a map is contributed.
Exits non-zero if any map fails the shape check, so CI can block a bad pull request.
"""
import argparse, shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from shelf import write_shelf  # noqa: E402

PICS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg"}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("maps")
    ap.add_argument("--site")
    a = ap.parse_args()
    root = Path(a.maps)
    bad = []
    for m in sorted(root.glob("*/map.json")):
        r = subprocess.run([sys.executable, str(HERE / "build.py"), str(m), "--out", str(m.parent)],
                           capture_output=True, text=True)
        status = "ok " if r.returncode == 0 else "BAD"
        print(status, m.parent.name, r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "")
        if r.returncode:
            print(r.stdout + r.stderr)
            bad.append(m.parent.name)
    write_shelf(root)
    if a.site:
        site = Path(a.site)
        shutil.rmtree(site, ignore_errors=True)
        site.mkdir(parents=True)
        shutil.copyfile(root / "index.html", site / "index.html")
        shutil.copyfile(root / "search.json", site / "search.json")
        for d in sorted(p for p in root.iterdir() if (p / "index.html").exists()):
            (site / d.name).mkdir()
            shutil.copyfile(d / "index.html", site / d.name / "index.html")
            for f in (d / "img").glob("*") if (d / "img").is_dir() else []:
                if f.suffix.lower() in PICS:
                    (site / d.name / "img").mkdir(exist_ok=True)
                    shutil.copyfile(f, site / d.name / "img" / f.name)
        (site / ".nojekyll").write_text("")
        # static routes that are not maps: the sign-in page (api/ functions are deployed by Vercel itself)
        for extra in ("signin",):
            src = HERE.parent.parent / extra
            if src.is_dir():
                shutil.copytree(src, site / extra, dirs_exist_ok=True)
    if bad:
        sys.exit(f"{len(bad)} map(s) failed: {', '.join(bad)}")
    print(f"built {len(list(root.glob('*/map.json')))} maps and the shelf")


if __name__ == "__main__":
    main()
