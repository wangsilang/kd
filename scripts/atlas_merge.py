#!/usr/bin/env python3
"""Merge Word Atlas (CC BY 4.0) metadata into the local memory-card data.

Dataset: https://github.com/designfuchen/word-atlas (data/word-atlas.json)
Content licence: CC BY 4.0, attribution "Word Atlas contributors（词光）".
Only fields actually present in the dataset are merged; local dictionary
definitions/examples are never overwritten. Illustrations and audio are
downloaded on demand for a bounded set of words so the static site stays small.

Usage: python scripts/atlas_merge.py [--assets 200] [--no-download]
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import urllib.request
from pathlib import Path

ROOT = Path("D:/MySrc/kdict")
DATA_JS = ROOT / "web" / "memory-cards-data.js"
ATLAS_JSON = ROOT / "data" / "word-atlas.json"
ASSETS = ROOT / "web" / "atlas"
CDN = "https://cdn.jsdelivr.net/gh/designfuchen/word-atlas@main/public/atlas"
DATASET_URL = "https://cdn.jsdelivr.net/gh/designfuchen/word-atlas@main/data/word-atlas.json"


def ensure_dataset() -> list[dict]:
    ATLAS_JSON.parent.mkdir(parents=True, exist_ok=True)
    if not ATLAS_JSON.is_file():
        print("downloading Word Atlas dataset ...")
        with urllib.request.urlopen(DATASET_URL, timeout=120) as r:
            ATLAS_JSON.write_bytes(r.read())
    return json.loads(ATLAS_JSON.read_text(encoding="utf-8"))


def compact(x: dict) -> dict:
    out = {"cefr": x.get("cefr") or "", "topic": x.get("topic") or "",
           "tip": (x.get("tip") or "")[:180]}
    for key, cap in (("col", 4), ("fam", 3), ("syn", 4), ("ant", 4)):
        out[key] = [str(v)[:80] for v in (x.get(key) or [])[:cap]]
    ex = []
    for e in (x.get("ex") or [])[:2]:
        if isinstance(e, dict) and e.get("en"):
            ex.append([str(e["en"])[:180], str(e.get("zh") or "")[:180]])
    out["ex"] = ex
    senses = x.get("senses") or []
    out["enSense"] = str(senses[0].get("en") or "")[:200] if senses and isinstance(senses[0], dict) else ""
    out["uk"] = x.get("uk") or ""
    out["us"] = x.get("us") or ""
    return out


def pick_assets(words: list[dict], limit: int) -> list[str]:
    """Rich cards first, then spread across CEFR levels and topics."""
    candidates = [w for w in words if w.get("atlas")]
    rich = [w for w in candidates if w.get("eg") or w.get("bi")]
    rest = [w for w in candidates if not (w.get("eg") or w.get("bi"))]
    picked, seen = [], set()
    for w in rich:
        key = w["front"].lower()
        if key not in seen:
            picked.append(key); seen.add(key)
        if len(picked) >= limit:
            return picked
    buckets: dict[tuple[str, str], list[dict]] = {}
    for w in rest:
        a = w["atlas"]
        buckets.setdefault((a.get("cefr") or "", a.get("topic") or ""), []).append(w)
    keys = sorted(buckets, key=lambda k: (k[0], k[1]))
    while len(picked) < limit:
        added = False
        for k in keys:
            if buckets[k]:
                w = buckets[k].pop(0)
                key = w["front"].lower()
                if key not in seen:
                    picked.append(key); seen.add(key); added = True
                if len(picked) >= limit:
                    break
        if not added:
            break
    return picked


def fetch(url: str, dest: Path) -> bool:
    if dest.is_file() and dest.stat().st_size > 0:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            data = r.read()
        if len(data) < 512:
            return False
        dest.write_bytes(data)
        return True
    except Exception:
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--assets", type=int, default=200)
    ap.add_argument("--no-download", action="store_true")
    args = ap.parse_args()

    atlas = ensure_dataset()
    by_word = {str(x.get("w") or "").lower(): x for x in atlas}
    raw = DATA_JS.read_text(encoding="utf-8")
    data = json.loads(raw[len("window.MC_DATA = "):].strip().rstrip(";"))
    merged = 0
    for w in data["words"]:
        x = by_word.get(str(w.get("front") or "").lower())
        if not x:
            continue
        w["atlas"] = compact(x)
        if not (w.get("ipa") or {}).get("uk") and x.get("uk"):
            w.setdefault("ipa", {})["uk"] = x["uk"]
        if not (w.get("ipa") or {}).get("us") and x.get("us"):
            w.setdefault("ipa", {})["us"] = x["us"]
        merged += 1
    targets = pick_assets(data["words"], args.assets)
    data["assetWords"] = targets
    DATA_JS.write_text("window.MC_DATA = " + json.dumps(data, ensure_ascii=False, indent=1) + ";\n",
                       encoding="utf-8", newline="\n")
    downloaded = 0
    if not args.no_download and targets:
        jobs = []
        for word in targets:
            jobs.append((f"{CDN}/img/{word}.webp", ASSETS / "img" / f"{word}.webp"))
            for sub in ("uk", "us", "ex"):
                jobs.append((f"{CDN}/audio/{sub}/{word}.mp3", ASSETS / "audio" / sub / f"{word}.mp3"))
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            for ok in pool.map(lambda j: fetch(*j), jobs):
                downloaded += int(ok)
    files = sum(1 for p in ASSETS.rglob("*") if p.is_file()) if ASSETS.is_dir() else 0
    print(json.dumps({"ok": True, "merged": merged, "assetWords": len(targets),
                      "downloaded": downloaded, "assetFiles": files,
                      "dataBytes": DATA_JS.stat().st_size,
                      "licence": "Word Atlas contributors（词光）· CC BY 4.0"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
