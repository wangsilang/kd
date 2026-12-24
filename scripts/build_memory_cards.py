#!/usr/bin/env python3
"""Build a self-contained local memory-card page (no flomo push).

Sources:
  * D:/Daily/kd_*.txt  - one queried word per line; one card per word.
  * sl-brain /api/call - card_list + card_get for random knowledge-card quizzes.

Outputs (next to --out):
  * memory-cards.html       (shell, no inline scripts)
  * memory-cards-data.js    (window.MC_DATA = {...}; word cards may carry eg/bi)
  * memory-cards.js         (Kolb x forgetting-cycle loop + Markji-style card abilities)
  * wtfm.css                (copied from the shared wtfm stylesheet)

Card abilities in the JS shell: answer line "---", grouped cloze [F#n#text],
[Choice#...], rich text/link/card reference, auto cloze for plain cards,
two reveal frames (English example / Chinese+English translation), progressive
reveal, three feedback buttons with next intervals, study toolbar, memory
history, curves, retention and calendar.
eg (English examples) and bi (bilingual pairs) come from the kd cache eg.au /
eg.bi fields, capped at RICH_BUDGET recent cards to bound the data file.
sl-brain cards keep structured claim / evidence / links / sources / metaShort
fields from card_get(body) and card_list meta, so they are first-class cards.
Use --shell-only to refresh html/js/css; --data-only to recollect word cards and
refresh the sl-brain snapshot (--keep-brain keeps the old snapshot).
At runtime the page auto-syncs with the sl-brain card pool through the
same-origin /api/call bridge configured in C:/ProgramData/Caddy/sites/cards.caddy
(card_list + card_get, read-only, cached in localStorage); the generated
snapshot is only the offline fallback.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
import urllib.request
import zlib
from pathlib import Path

WTFM_CSS = Path("C:/Users/sealongwang/.workbuddy/skills/sl-web/web/wtfm.css")
CACHE_DB = Path("C:/Users/sealongwang/.cache/kdcache/kd_data.db")
DAILY_DIR = Path("D:/Daily")
BRAIN_URL = "http://brain.localhost/api/call"


def brain_call(op: str, params: dict, timeout: float = 6.0) -> dict:
    body = json.dumps({"op": op, "params": params, "agent": "anna"}).encode("utf-8")
    req = urllib.request.Request(BRAIN_URL, data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


RICH_BUDGET = 6000  # cap example sentences so the generated data file stays small


def examples(obj: dict) -> tuple[list[str], list[list[str]]]:
    """English example sentences (frame 1) and bilingual pairs (frame 2)."""
    eg = obj.get("eg") or {}
    en: list[str] = []
    bi: list[list[str]] = []
    for row in (eg.get("au") or [])[:3]:
        if row and row[0]:
            en.append(str(row[0])[:180])
    for row in (eg.get("bi") or [])[:3]:
        if not row or not row[0]:
            continue
        e, z = str(row[0])[:180], str(row[1] or "")[:180] if len(row) > 1 else ""
        if z:
            bi.append([e, z])
        else:
            en.append(e)
    if not en and bi:
        en = [bi[0][0]]
    return en[:2], bi[:2]


def collect_words(daily: Path, cache_db: Path) -> list[dict]:
    """Historical words: the kd cache DB (all past queries, with definitions)
    plus any D:/Daily/kd_*.txt logs. Most recently queried first.
    Recently queried cards also carry eg (English sentences) and bi (bilingual
    pairs) for the two reveal frames; capped by RICH_BUDGET."""
    words: list[dict] = []
    seen: set[str] = set()
    rich = [RICH_BUDGET]

    def add(front: str, back: str = "", ts: str = "", eg: list[str] | None = None,
            bi: list[list[str]] | None = None) -> None:
        w = str(front or "").strip()
        if not w or w.startswith("#") or w.lower() == "exit" or w.lower() in seen:
            return
        seen.add(w.lower())
        card = {"front": w, "back": back[:300], "ts": ts}
        if rich[0] > 0 and (eg or bi):
            card["eg"] = eg or []
            card["bi"] = bi or []
            rich[0] -= 1
        words.append(card)

    if cache_db.is_file():
        try:
            con = sqlite3.connect("file:" + cache_db.as_posix() + "?mode=ro", uri=True)
            for table in ("en", "ch"):
                for q, detail, ts in con.execute(
                        f"select query, detail, update_time from {table} order by update_time desc"):
                    back, eg, bi = "", [], []
                    try:
                        obj = json.loads(zlib.decompress(detail).decode("utf-8"))
                        para = " ".join(str(x) for x in (obj.get("para") or []))
                        pron = obj.get("pron") or {}
                        p = " / ".join(f"{k}:{v}" for k, v in pron.items() if v)
                        back = (p + "  " + para).strip()
                        eg, bi = examples(obj)
                    except Exception:
                        pass
                    add(q, back, str(ts or ""), eg, bi)
            con.close()
        except Exception as e:
            print("kd cache DB unavailable:", e)

    for f in sorted(daily.glob("kd_*.txt")):
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            add(line.strip())
    return words


def plain(text: str, limit: int = 320) -> str:
    t = re.sub(r"^>.*?\[!.*?\].*$", "", text, flags=re.M)   # drop callout markers
    t = re.sub(r"^[#>\-\*]+\s*", "", t, flags=re.M)
    t = re.sub(r"\[\[(.*?)\]\]", r"\1", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:limit] + ("…" if len(t) > limit else "")


def sections(body: str) -> dict:
    """Keep the structure of a sl-brain card: conclusion / evidence / links / sources."""
    out = {"claim": "", "evidence": "", "links": [], "sources": ""}
    cur = None
    for line in body.splitlines():
        if line.startswith("## "):
            h = line[3:].strip()
            cur = ("evidence" if h == "证据" else "links" if h in ("关联", "产出知识卡")
                   else "sources" if h == "来源" else None)
            continue
        if re.match(r"^>\s*\[!", line):   # callout header, not the conclusion
            continue
        m = re.match(r"^>\s*(.+)$", line)
        if m and not out["claim"]:
            out["claim"] = m.group(1).strip()
        if cur == "evidence" and line.strip().startswith("- "):
            out["evidence"] += line.strip()[2:].strip() + "\n"
        elif cur == "links":
            out["links"].extend(re.findall(r"\[\[(.*?)\]\]", line))
        elif cur == "sources" and line.strip():
            out["sources"] += line.strip().lstrip("- ").strip("`") + "\n"
    out["evidence"] = re.sub(r"\[\[(.*?)\]\]", r"\1", out["evidence"]).strip()[:500]
    out["sources"] = out["sources"].strip()[:240]
    out["links"] = out["links"][:4]
    return out


def collect_brain_cards(limit: int = 40) -> list[dict]:
    """sl-brain cards are first-class cards: conclusion + evidence/links/sources/meta."""
    try:
        listing = brain_call("card_list", {"limit": limit})
    except Exception as e:
        print("sl-brain card_list unavailable:", e)
        return []
    cards = listing.get("cards") or []
    out = []
    for c in cards[:limit]:
        cid = c.get("id") or ""
        front = c.get("aspect") or c.get("title") or cid
        body, back = "", ""
        try:
            got = brain_call("card_get", {"id": cid})
            body = got.get("body") or ""
            back = plain(body) or plain(str(got.get("meta") or ""))
        except Exception:
            pass
        if not back:
            back = "（此卡仅有标题：请回到 sl-brain 查看正文）"
        sec = sections(body)
        parts = []
        for label, key in (("类型", "type"), ("立场", "stance"), ("置信", "confidence"),
                           ("半衰期", "half_life_days"), ("更新", "updated"), ("标签", "key")):
            v = c.get(key)
            if v:
                parts.append(label + " " + str(v)[:60])
        links = []
        for ref in sec["links"]:
            m = re.search(r"[kse]-[0-9a-f]{8,}", ref)
            links.append("[Card#ID/%s#%s]" % (m.group(0) if m else "ref", ref[:60]))
        claim = sec["claim"] or back
        if claim == front:
            claim = back
        out.append({"id": "b:" + cid, "kind": "brain", "front": front,
                    "back": back, "title": c.get("title") or front,
                    "tags": c.get("key") or "", "claim": claim,
                    "evidence": sec["evidence"], "links": links,
                    "sources": sec["sources"], "metaShort": " · ".join(parts)})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--daily-dir", default="D:/Daily")
    ap.add_argument("--cache-db", default=str(CACHE_DB))
    ap.add_argument("--out", default="D:/MySrc/kdict/web/memory-cards.html")
    ap.add_argument("--brain-limit", type=int, default=500)
    ap.add_argument("--shell-only", action="store_true",
                    help="rewrite only the html/js/css shell from embedded templates (keep data file)")
    ap.add_argument("--data-only", action="store_true",
                    help="recollect word cards with example sentences and refresh sl-brain cards")
    ap.add_argument("--keep-brain", action="store_true",
                    help="with --data-only, keep the existing sl-brain card snapshot")
    args = ap.parse_args()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.data_only:
        words = collect_words(Path(args.daily_dir), Path(args.cache_db))
        data_path = out.parent / "memory-cards-data.js"
        old = {}
        if data_path.is_file():
            try:
                old = json.loads(data_path.read_text(encoding="utf-8")[len("window.MC_DATA = "):].strip().rstrip(";"))
            except Exception as e:
                print("old data unreadable:", e)
        brain = collect_brain_cards(args.brain_limit) if not args.keep_brain else []
        if not brain:
            brain = old.get("brainCards") or []
        data = {"words": words, "brainCards": brain,
                "intervals": old.get("intervals") or [0, 1, 2, 4, 7, 15, 30],
                "generatedAt": __import__("datetime").datetime.now().isoformat(timespec="seconds")}
        data_path.write_text("window.MC_DATA = " + json.dumps(data, ensure_ascii=False, indent=1) + ";\n",
                             encoding="utf-8", newline="\n")
        print(json.dumps({"ok": True, "dataOnly": True, "words": len(words),
                          "withExamples": sum(1 for w in words if w.get("eg") or w.get("bi")),
                          "brainCards": len(data["brainCards"]),
                          "dataBytes": data_path.stat().st_size}, ensure_ascii=False))
        return 0
    if args.shell_only:
        (out.parent / "memory-cards.js").write_text(JS, encoding="utf-8", newline="\n")
        if WTFM_CSS.is_file():
            shutil.copy2(WTFM_CSS, out.parent / "wtfm.css")
        out.write_text(HTML, encoding="utf-8", newline="\n")
        print(json.dumps({"ok": True, "shellOnly": True, "out": str(out),
                          "css": (out.parent / "wtfm.css").is_file()}, ensure_ascii=False))
        return 0
    words = collect_words(Path(args.daily_dir), Path(args.cache_db))
    brain = collect_brain_cards(args.brain_limit)
    data = {"words": words, "brainCards": brain,
            "intervals": [0, 1, 2, 4, 7, 15, 30],
            "generatedAt": __import__("datetime").datetime.now().isoformat(timespec="seconds")}

    word_cards = [{"id": "w:" + w["front"].lower(), "kind": "word",
                   "front": w["front"], "back": w["back"], "title": w["front"]} for w in words]
    (out.parent / "memory-cards-data.js").write_text(
        "window.MC_DATA = " + json.dumps(data, ensure_ascii=False, indent=1) + ";\n",
        encoding="utf-8", newline="\n")
    (out.parent / "memory-cards.js").write_text(JS, encoding="utf-8", newline="\n")
    if WTFM_CSS.is_file():
        shutil.copy2(WTFM_CSS, out.parent / "wtfm.css")
    out.write_text(HTML, encoding="utf-8", newline="\n")
    print(json.dumps({"ok": True, "out": str(out), "wordCards": len(word_cards),
                      "withDefinition": sum(1 for w in words if w["back"]),
                      "brainCards": len(brain), "css": (out.parent / "wtfm.css").is_file(),
                      "dataBytes": (out.parent / "memory-cards-data.js").stat().st_size},
                     ensure_ascii=False))
    return 0


HTML = """<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>记忆卡片 · Kolb × 记忆曲线</title>
<link rel="stylesheet" href="wtfm.css">
</head><body class="page mc2-page">
<header class="mc2-top">
  <div class="mc2-top-row">
    <div><h1>记忆卡片</h1><p>单词卡 + sl-brain 知识卡 · Kolb 四阶段 × 记忆曲线 · 答案线 / 挖空 / 认识·模糊·忘记</p></div>
    <div class="mc2-date" id="mc2-date"></div>
  </div>
  <div class="mc2-progress"><div class="mc2-progress-bar"><i id="mc2-progress-fill"></i></div><span id="mc2-progress-text">今日待学 —</span></div>
  <div class="mc2-pool"><span id="mc2-pool-text">卡片池：本地快照 —</span>
    <button type="button" class="mc2-pool-refresh" id="mc2-pool-refresh">刷新卡片池</button></div>
  <nav class="mc2-tabs" role="tablist" aria-label="页面切换">
    <button type="button" class="mc2-tab active" data-view="study" role="tab" aria-selected="true">复习</button>
    <button type="button" class="mc2-tab" data-view="library" role="tab" aria-selected="false">牌库</button>
    <button type="button" class="mc2-tab" data-view="stats" role="tab" aria-selected="false">统计</button>
  </nav>
</header>
<main class="page-main">

<section class="mc2-view" id="mc2-view-study">
  <div class="mc2-stage" id="mc2-stage">
    <div class="mc2-stage-head">
      <span class="mc-tag mc2-tag" id="mc2-card-tag">—</span>
      <span class="mc2-stage-pos" id="mc2-card-pos">0/0</span>
    </div>
    <div class="mc2-card" id="mc2-card" role="button" tabindex="0" aria-label="点击卡片显示答案">
      <div class="mc2-card-front" id="mc2-card-front">（未选卡片）</div>
      <div class="mc2-card-body" id="mc2-card-body"></div>
    </div>
    <div class="mc2-hint-row">
      <p class="mc2-hint" id="mc2-hint">点击卡片显示答案</p>
      <button type="button" class="mc2-show-all" id="mc2-show-all">查看答案</button>
    </div>
  </div>
  <div id="mc-grade" class="mc-grade mc2-grade" hidden></div>
  <div class="mc2-toolbar" id="mc2-toolbar"></div>

  <details class="mc2-fold" id="mc2-kolb"><summary>深度学习 · Kolb 四阶段 <small>CE → RO → AC → AE（可选，完成后同样进入反馈）</small></summary>
    <p id="mc-stage-hint" class="mc2-fold-hint">从今日路径选一张卡开始；此处产出会写入卡片笔记。</p>
    <div id="mc-steps" class="mc-steps"></div>
  </details>

  <details class="mc2-fold mc2-fold-input"><summary>今日压缩卡 <small>用一句话写下今天最值得带走的规律，写完即完成反馈循环</small></summary>
    <textarea id="mc-compress" class="mc-textarea" rows="3" placeholder="例如：Kolb 的 AC 阶段才是把单词变成自己规则的一步"></textarea>
    <button type="button" id="mc-compress-save" class="mc-btn">保存压缩卡</button>
    <p id="mc-compress-status" class="mc-status" role="status" aria-live="polite"></p></details>
</section>

<section class="mc2-view" id="mc2-view-library" hidden>
  <section class="entry-section"><div class="section-title-row"><div><h2>今日路径</h2><p id="mc-queue-info">正在生成队列…</p></div></div>
    <div id="mc-queue" class="entry-grid"></div></section>
  <section class="entry-section"><div class="section-title-row"><div><h2>入口测验</h2><p>先考再学：随机 5 张，凭第一反应自评。</p></div></div>
    <button type="button" id="mc-test-start" class="mc-btn">开始 5 题测验</button>
    <div id="mc-test" class="mc-test"></div></section>
  <section class="entry-section"><div class="section-title-row"><div><h2>卡片记忆历史</h2><p>点选上方任意卡片，查看其反馈记录、遗忘与难度轨迹。</p></div></div>
    <div id="mc2-history" class="mc2-history">（未选卡片）</div></section>
</section>

<section class="mc2-view" id="mc2-view-stats" hidden>
  <section class="entry-section"><div class="section-title-row"><div><h2>反馈与统计</h2><p id="mc-stats">—</p></div></div></section>
  <section class="entry-section"><div class="section-title-row"><div><h2>遗忘曲线 · 难度曲线</h2><p>最近 14 天反馈中的「忘记」占比；样本越多越准。</p></div></div>
    <div id="mc2-curves" class="mc2-curves"></div></section>
  <section class="entry-section"><div class="section-title-row"><div><h2>记忆持久度</h2><p>当前各阶段卡片数（阶段越高，间隔越长）。</p></div></div>
    <div id="mc2-retention" class="mc2-retention"></div></section>
  <section class="entry-section"><div class="section-title-row"><div><h2>学习日历</h2><p>最近 35 天，有反馈记录的日子高亮（签到回顾）。</p></div></div>
    <div id="mc2-calendar" class="mc2-calendar"></div></section>
  <section class="entry-section"><div class="section-title-row"><div><h2>学习底栏设置</h2><p>参考墨墨「学习工具底栏」：固定返回上一张 / 隐藏答案，其余可开关。</p></div></div>
    <div id="mc2-settings" class="mc2-settings"></div>
    <button type="button" id="mc-reset" class="mc-btn">清空复习进度</button></section>
</section>
</main>
<footer class="beian"><span>Local memory cards · no cloud push</span><span id="mc-generated"></span></footer>
<script src="memory-cards-data.js" defer></script>
<script src="memory-cards.js" defer></script>
</body></html>
"""

JS = r"""/* Markji-style card abilities on top of the Kolb x forgetting-curve loop.
 * Card abilities (UI/UX, not palette):
 *  - answer line "---" -> progressive "click to show more" segments
 *  - [F#n#text] -> grouped cloze; click a blank or blank space to reveal
 *  - [Choice#params# ... ] -> interactive single/multi choice with answer + explanation
 *  - [T#B#], [T#link/"url"#], [Card#ID/..#] -> rich text, link, card reference
 *  - auto card-making: plain word/brain cards get an answer line + grouped cloze at render time
 *  - reveal-all / hide-answer / three feedback buttons with next-interval labels
 *  - auto next card, previous card, keyboard 1/2/3 + Space + Left + A + H
 *  - known / pause / handwriting pad / configurable study toolbar
 *  - memory history, forgetting & difficulty curve, retention, study calendar
 * Data file and the generator's collection logic stay untouched. */
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const D = window.MC_DATA || { words: [], brainCards: [], intervals: [0,1,2,4,7,15,30] };
  const KEY = 'mc-progress-v1', HKEY = 'mc-history-v1', SKEY = 'mc-settings-v1', CKEY = 'mc-compress-v1';
  const POOL = 'mc-brain-pool-v1', POOL_TTL = 6 * 3600000, POLL = 5 * 60000;
  const DAY = 86400000, INTS = D.intervals;
  const load = (k, d) => { try { return JSON.parse(localStorage.getItem(k) || 'null') || d; } catch (e) { return d; } };
  let progress = load(KEY, {}), hist = load(HKEY, []);
  if (!Array.isArray(hist)) hist = [];
  const save = () => localStorage.setItem(KEY, JSON.stringify(progress));
  const saveHist = () => localStorage.setItem(HKEY, JSON.stringify(hist.slice(-4000)));
  const settings = Object.assign({ feedback:true, pad:false, known:true, pause:true }, load(SKEY, {}));
  const saveSettings = () => localStorage.setItem(SKEY, JSON.stringify(settings));

  let all, byId;
  function buildIndex() {
    all = [].concat(
      D.words.map(w => typeof w === 'string'
        ? { id:'w:'+w.toLowerCase(), kind:'word', front:w, back:'', title:w, eg:[], bi:[] }
        : { id:'w:'+String(w.front||'').toLowerCase(), kind:'word', front:w.front, back:w.back||'',
            title:w.front, eg:w.eg||[], bi:w.bi||[] }),
      D.brainCards.map(c => ({ id:c.id, kind:c.kind, front:c.front, back:c.back, title:c.title,
        eg:[], bi:[], claim:c.claim||'', evidence:c.evidence||'', links:c.links||[],
        sources:c.sources||'', metaShort:c.metaShort||'' })));
    byId = Object.fromEntries(all.map(c => [c.id, c]));
  }
  buildIndex();
  const rec = id => progress[id] || (progress[id] = { stage:0, due:0, reps:0, lapses:0, last:0 });
  const shuffled = a => a.slice().sort(() => Math.random() - 0.5);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g,
    ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  const fmtDue = t => t <= Date.now() ? '到期' : new Date(t).toLocaleDateString();
  const dayKey = t => new Date(t).toLocaleDateString('sv-SE');
  const label = n => n <= 0 ? '10 分钟后' : (n + ' 天后');

  let session = { q: [], i: 0, done: 0, stack: [] };
  let state = { card: null, segs: [], groups: new Set(), allGroups: new Set(),
                revealed: new Set(), choicePicked: {} };

  /* ---------- card content compiler (Markji-like syntax) ---------- */
  function inlineMarkup(text, groups) {
    let s = esc(text);
    const blanks = [];
    s = s.replace(/\[F#(\d+)#([\s\S]*?)\]/g, (m, n, v) => {
      groups.add(Number(n)); blanks.push({ g:Number(n), v });
      return '\u0001B' + (blanks.length - 1) + '\u0001';
    });
    s = s.replace(/\[T#B#([\s\S]*?)\]/g, '<b>$1</b>');
    s = s.replace(/\[T#link\/&quot;([^&]+)&quot;#([\s\S]*?)\]/g, (m, u, t) =>
      /^https?:\/\//.test(u.replace(/&amp;/g, '&'))
        ? '<a href="' + u + '" target="_blank" rel="noopener">' + t + '</a>' : t);
    s = s.replace(/\[Card#ID\/([^#]+)#([\s\S]*?)\]/g, (m, id, t) =>
      '<span class="mc2-ref" title="卡片引用">' + t + '</span>');
    s = s.replace(/\u0001B(\d+)\u0001/g, (m, i) => {
      const b = blanks[Number(i)];
      return '<span class="mc2-cloze" data-g="' + b.g + '" title="点击展开这一组挖空">' + b.v + '</span>';
    });
    return s;
  }

  function autoMake(c, text) {
    if (/\[F#|(^|\n)\s*---\s*(\n|$)|\[Choice#/.test(text)) return text;
    const keys = String(c.front || '').toLowerCase()
      .split(/[^a-z0-9\u4e00-\u9fa5]+/).filter(w => w.length >= 3).slice(0, 3);
    let n = 0;
    keys.forEach(k => {
      const re = new RegExp('(' + k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ')', 'i');
      if (re.test(text)) text = text.replace(re, '[F#' + (++n) + '#$1]');
    });
    if (!n) {
      // no English keyword in a Chinese definition: cloak the longest meaning phrase
      const lines = text.split('\n');
      for (let li = 0; li < lines.length && !n; li++) {
        const cand = (lines[li].match(/[^\s，,；;。.（）()\[\]]{2,14}/g) || [])
          .filter(x => /[\u4e00-\u9fa5]{2,}/.test(x) && !/[ˌˈ]/.test(x))
          .sort((a, b) => b.length - a.length)[0];
        if (cand) { lines[li] = lines[li].replace(cand, '[F#1#' + cand + ']'); n = 1; }
      }
      text = lines.join('\n');
    }
    return '---\n' + text;
  }

  function markupLines(text, groups) {
    return text.split('\n').map(l => inlineMarkup(l, groups)).join('<br>');
  }
  function injectCloze(text, front, groups) {
    const f = String(front || '');
    let keys = f.split(/[·\s,，/、|]+/).map(x => x.trim()).filter(Boolean)
      .concat(f.toLowerCase().split(/[^a-z0-9]+/).filter(w => w.length >= 3));
    (f.match(/[\u4e00-\u9fa5]{2,}/g) || []).forEach(z => {
      for (let n = Math.min(6, z.length); n >= 2; n--) keys.push(z.slice(0, n));
    });
    keys = keys.filter(w => w.length >= 2).sort((a, b) => b.length - a.length);
    for (const k of keys) {
      const re = new RegExp('(' + k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ')', 'i');
      if (re.test(text)) { groups.add(1); return text.replace(re, '[F#1#$1]'); }
    }
    return text;
  }
  function noteFrame(c, segs, groups) {
    const note = rec(c.id).note;
    if (note) segs.push({ kind:'text', frame:'点击显示更多 · 我的理解',
                          html:markupLines(note, groups), hidden:true });
    return { segs, groups };
  }
  /* Word cards: 1) English example, 2) Chinese + English translation.
   * Data comes from the kd cache eg.bi / eg.au; missing items are labelled honestly. */
  function compileFrames(c) {
    if (c.kind !== 'word') return compileBrainFrames(c);
    const groups = new Set(), segs = [];
    const ex = (c.eg || []).filter(Boolean), bi = (c.bi || []).filter(x => x && x[0]);
    let f1 = ex.slice(0, 2).join('\n');
    if (f1) f1 = markupLines(injectCloze(f1, c.front, groups), groups);
    if (!f1) f1 = '<i>no direct mapping：缓存中无该词英文例句</i>';
    segs.push({ kind:'text', frame:'点击显示更多 · 英文例句', html:f1, hidden:true });
    let f2 = bi.slice(0, 2).map(x => x[0] + '\n' + (x[1] || '')).join('\n');
    if (f2) f2 = markupLines(f2, groups);
    else f2 = markupLines((ex[0] ? ex[0] + '\n' : '') +
      (c.back || 'no direct mapping：无中英翻译与释义'), groups);
    segs.push({ kind:'text', frame:'点击显示更多 · 中文和英文的翻译', html:f2, hidden:true });
    return noteFrame(c, segs, groups);
  }
  /* sl-brain cards are first-class too: 1) card conclusion (cloze on the aspect),
   * 2) evidence / linked cards / sources / meta. Built from card_get(body) + card_list meta. */
  function compileBrainFrames(c) {
    const groups = new Set(), segs = [];
    const claim = c.claim || c.back || '（此卡仅有标题：请回到 sl-brain 查看正文）';
    segs.push({ kind:'text', frame:'点击显示更多 · 卡片结论',
                html:markupLines(injectCloze(claim, c.front, groups), groups), hidden:true });
    const lines = [];
    if (c.evidence) lines.push('证据：' + c.evidence);
    (c.links || []).forEach(x => lines.push(x));
    if (c.sources) lines.push('来源：' + c.sources);
    if (c.metaShort) lines.push(c.metaShort);
    if (!lines.length) lines.push('no direct mapping：该卡无证据 / 关联 / 来源字段');
    segs.push({ kind:'text', frame:'点击显示更多 · 证据 · 关联 · 来源',
                html:markupLines(lines.join('\n'), groups), hidden:true });
    return noteFrame(c, segs, groups);
  }

  function compile(c) {
    const syntax = /\[F#|(^|\n)\s*---\s*(\n|$)|\[Choice#/.test(c.back || '');
    return syntax ? compileSyntax(c) : compileFrames(c);
  }
  function compileSyntax(c) {
    let text = autoMake(c, c.back || '（此卡暂无内置释义：在 Kolb 的 AC 阶段写下你自己的理解）');
    const note = rec(c.id).note;
    if (note) text += '\n---\n我的理解：' + note;
    const groups = new Set(), segs = [];
    let hidden = false, buf = [], choice = null;
    const flush = () => { if (buf.length) { segs.push({ kind:'text', html:buf.join('<br>'), hidden }); buf = []; } };
    const flushChoice = () => {
      if (!choice) return;
      const params = (choice.raw.match(/^\[Choice#([^#]*)#/) || [])[1] || '';
      const opts = choice.lines.map(l => {
        const m = l.match(/^\s*([*+\-])\s+(.*)$/);
        return m ? { ok:m[1] === '*' || m[1] === '+', text:m[2] } : null;
      }).filter(Boolean);
      let order = opts.map((o, i) => i);
      if (!/fixed/.test(params)) order = shuffled(order);
      segs.push({ kind:'choice', hidden, params, opts, order });
      choice = null;
    };
    text.split('\n').forEach(line => {
      if (/^\[Choice#/.test(line)) { flush(); choice = { raw:line, lines:[] }; return; }
      if (choice) {
        if (line.trim() === ']') { flushChoice(); return; }
        choice.lines.push(line); choice.raw += '\n' + line; return;
      }
      if (/^\s*---\s*$/.test(line)) { flush(); hidden = true; return; }
      buf.push(inlineMarkup(line, groups));
    });
    flush(); if (choice) flushChoice();
    return { segs, groups };
  }

  /* ---------- study stage ---------- */
  function renderBody() {
    const box = $('mc2-card-body'); box.replaceChildren();
    const firstMasked = state.segs.findIndex((s, j) => !state.revealed.has(j));
    state.segs.forEach((seg, i) => {
      const el = document.createElement('div');
      el.className = 'mc2-seg' + (seg.kind === 'choice' ? ' mc2-choice' : '');
      el.dataset.i = i;
      if (state.revealed.has(i)) el.classList.add('shown');
      else { el.classList.add('masked'); if (i === firstMasked) el.classList.add('next'); }
      el.dataset.frame = seg.frame || '点击显示更多';
      const inner = document.createElement('div'); inner.className = 'mc2-seg-inner';
      if (seg.kind === 'choice') fillChoice(inner, seg, i); else inner.innerHTML = seg.html;
      el.append(inner);
      el.addEventListener('click', ev => {
        if (state.revealed.has(i)) return;
        ev.stopPropagation(); state.revealed.add(i); renderBody(); maybeGrade();
      });
      box.append(el);
    });
    box.querySelectorAll('.mc2-cloze').forEach(sp => {
      if (state.groups.has(Number(sp.dataset.g))) sp.classList.add('shown');
      sp.addEventListener('click', ev => { ev.stopPropagation(); revealGroup(Number(sp.dataset.g)); });
    });
    box.querySelectorAll('.mc2-opt').forEach(b => b.addEventListener('click', ev => {
      ev.stopPropagation(); pickOption(b, Number(b.dataset.seg));
    }));
    box.querySelectorAll('a').forEach(a => a.addEventListener('click', ev => ev.stopPropagation()));
  }

  function fillChoice(el, seg, i) {
    const title = document.createElement('p'); title.className = 'mc2-choice-title';
    title.textContent = /multi/.test(seg.params) ? '多选题（可选多项）' : '单选题';
    el.append(title);
    seg.order.forEach(oi => {
      const o = seg.opts[oi]; if (!o) return;
      const b = document.createElement('button'); b.type = 'button';
      b.className = 'mc2-opt'; b.dataset.seg = i; b.dataset.opt = oi;
      b.textContent = o.text;
      const picked = (state.choicePicked[i] || []).indexOf(oi) >= 0;
      if (picked) b.classList.add(o.ok ? 'right' : 'wrong');
      else if (state.choicePicked[i]) b.classList.add(o.ok ? 'missed' : 'dim');
      el.append(b);
    });
    if (state.choicePicked[i]) {
      const p = document.createElement('p'); p.className = 'mc2-choice-answer';
      const ok = seg.opts.every((o, oi) => o.ok === ((state.choicePicked[i] || []).indexOf(oi) >= 0));
      p.textContent = ok ? '回答正确' : '正确答案已标出（绿=应选）';
      el.append(p);
    }
  }

  function pickOption(b, si) {
    const seg = state.segs[si]; if (!seg || seg.kind !== 'choice') return;
    const oi = Number(b.dataset.opt);
    let picked = state.choicePicked[si] || [];
    if (/multi/.test(seg.params)) picked = picked.indexOf(oi) >= 0 ? picked : picked.concat([oi]);
    else picked = [oi];
    state.choicePicked[si] = picked;
    renderBody(); maybeGrade();
  }

  function revealGroup(g) { state.groups.add(g); renderBody(); maybeGrade(); }
  function revealAll() {
    state.segs.forEach((s, i) => state.revealed.add(i));
    state.allGroups.forEach(g => state.groups.add(g));
    state.segs.forEach((s, i) => {
      if (s.kind === 'choice' && !state.choicePicked[i])
        state.choicePicked[i] = s.opts.map((o, oi) => o.ok ? oi : -1).filter(x => x >= 0);
    });
    renderBody(); maybeGrade();
  }
  function hideAnswer() {
    state.revealed = new Set(); state.groups = new Set(); state.choicePicked = {};
    $('mc-grade').hidden = true; $('mc-grade').replaceChildren();
    renderBody(); updateHint();
  }
  function revealNext() {
    if (!state.card) return;
    const i = state.segs.findIndex((s, j) => !state.revealed.has(j));
    if (i >= 0) { state.revealed.add(i); renderBody(); maybeGrade(); return; }
    const rest = [...state.allGroups].filter(g => !state.groups.has(g)).sort((a, b) => a - b);
    if (rest.length) { revealGroup(rest[0]); return; }
    const c = state.segs.findIndex((s, j) => s.kind === 'choice' && !state.choicePicked[j]);
    if (c >= 0) {
      const s = state.segs[c];
      state.choicePicked[c] = s.opts.map((o, oi) => o.ok ? oi : -1).filter(x => x >= 0);
      renderBody(); maybeGrade(); return;
    }
    maybeGrade();
  }
  function complete() {
    if (!state.card) return false;
    return state.segs.every((s, i) => state.revealed.has(i))
      && [...state.allGroups].every(g => state.groups.has(g))
      && state.segs.every((s, i) => s.kind !== 'choice' || state.choicePicked[i]);
  }
  function updateHint() {
    const h = $('mc2-hint');
    if (!state.card) { h.textContent = '点击卡片显示答案'; return; }
    if (complete()) h.textContent = '答案已全部显示 · 请选择下方的记忆反馈';
    else if (state.segs.some((s, i) => !state.revealed.has(i))) h.textContent = '点击卡片显示更多（空格键）';
    else h.textContent = '点击空白处依次显示挖空答案（空格键）';
  }
  function maybeGrade() { updateHint(); if (complete() && settings.feedback) showGrade(); }

  function showGrade() {
    const g = $('mc-grade'); g.hidden = false; g.replaceChildren();
    const t = document.createElement('p');
    t.textContent = '这次掌握得如何？按钮下方为下次复习间隔 · ' + (session.done + ' / ' + session.q.length + ' 已完成');
    g.append(t);
    const r = rec(state.card.id);
    [['忘记', 0, label(0)], ['模糊', 1, label(INTS[r.stage] || 1)],
     ['认识', 2, label(INTS[Math.min(INTS.length - 1, r.stage + 1)] || 1)]].forEach(([txt, v, iv]) => {
      const b = document.createElement('button'); b.type = 'button';
      b.className = 'mc-btn mc2-grade-btn mc2-g' + v;
      b.innerHTML = '<strong></strong><small></small>';
      b.querySelector('strong').textContent = txt;
      b.querySelector('small').textContent = iv;
      let timer = null, suppress = false;
      b.addEventListener('click', () => { if (suppress) { suppress = false; return; } grade(v); });
      // long-press a feedback button hides the answer (Markji), without grading
      b.addEventListener('pointerdown', () => {
        timer = setTimeout(() => { timer = null; suppress = true; hideAnswer(); }, 600);
      });
      ['pointerup', 'pointerleave', 'pointercancel'].forEach(e =>
        b.addEventListener(e, () => { if (timer) { clearTimeout(timer); timer = null; } }));
      g.append(b);
    });
  }

  function grade(g) {
    const c = state.card; if (!c) return;
    const r = rec(c.id);
    if (g === 0) { r.stage = 0; r.lapses++; r.due = Date.now() + 10 * 60000; }
    else { r.stage = Math.min(INTS.length - 1, r.stage + (g === 2 ? 1 : 0)); r.due = Date.now() + (INTS[r.stage] || 1) * DAY; }
    r.reps++; r.last = Date.now(); save();
    hist.push({ id:c.id, t:Date.now(), g, stage:r.stage, due:r.due }); saveHist();
    $('mc-grade').hidden = true; $('mc-grade').replaceChildren();
    session.done++;
    renderProgress(); renderQueue(); renderStats(); renderHistory(c.id);
    renderCurves(); renderCalendar(); renderRetention();
    nextCard();
  }

  /* ---------- session / navigation ---------- */
  function queue() {
    const now = Date.now();
    const live = all.filter(c => !progress[c.id]?.known && !progress[c.id]?.paused);
    const due = live.filter(c => (progress[c.id]?.due || 0) <= now && progress[c.id]?.reps > 0);
    const fresh = live.filter(c => !progress[c.id] || !progress[c.id].reps);
    const freshRich = fresh.filter(c => c.kind === 'word' && (c.eg?.length || c.bi?.length));
    const brainFresh = fresh.filter(c => c.kind !== 'word');
    const freshPlain = fresh.filter(c => c.kind === 'word' && !c.eg?.length && !c.bi?.length);
    const quiz = shuffled(D.brainCards).slice(0, 3).map(c => byId[c.id]).filter(Boolean);
    return shuffled(due).concat(shuffled(brainFresh).slice(0, 4), shuffled(freshRich).slice(0, 8),
      shuffled(freshPlain).slice(0, 2), quiz)
      .filter((c, i, a) => c && a.findIndex(x => x.id === c.id) === i).slice(0, 20);
  }
  function renderProgress() {
    const total = session.q.length || 1;
    const pct = Math.min(100, Math.round(session.done / total * 100));
    $('mc2-progress-fill').style.width = pct + '%';
    $('mc2-progress-text').textContent = '今日待学 ' + Math.max(0, total - session.done) + ' 张 · 已完成 ' + session.done + '/' + total + ' · ' + pct + '%';
  }
  function openCard(id, fromSession) {
    const c = byId[id]; if (!c) return;
    if (!fromSession) {
      session.stack.push(state.card ? state.card.id : null);
      session.q.splice(session.i, 0, c);
    }
    const built = compile(c);
    state = { card:c, segs:built.segs, groups:new Set(), allGroups:built.groups,
              revealed:new Set(), choicePicked:{} };
    $('mc2-card-tag').textContent = c.kind === 'word' ? 'word · 单词卡' : 'sl-brain · 知识卡';
    $('mc2-card-front').textContent = c.front || '（无卡面）';
    $('mc2-card-pos').textContent = (session.i + 1) + '/' + session.q.length;
    $('mc-grade').hidden = true; $('mc-grade').replaceChildren();
    renderBody(); updateHint(); renderToolbar(); buildKolb(c); renderHistory(c.id);
    switchView('study');
    $('mc2-stage').scrollIntoView({ behavior:'smooth', block:'start' });
  }
  function nextCard() {
    if (state.card) session.stack.push(state.card.id);
    session.i++;
    if (session.i >= session.q.length) {
      state = { card:null, segs:[], groups:new Set(), allGroups:new Set(), revealed:new Set(), choicePicked:{} };
      $('mc2-card-front').textContent = '今天的学习规划已全部完成';
      $('mc2-card-body').replaceChildren(); $('mc2-card-pos').textContent = session.q.length + '/' + session.q.length;
      $('mc2-card-tag').textContent = '完成';
      $('mc2-hint').textContent = '可在「牌库」里点选任意卡片继续，或到「统计」查看遗忘曲线';
      $('mc-steps').replaceChildren(); $('mc2-toolbar').replaceChildren();
      return;
    }
    openCard(session.q[session.i].id, true);
  }
  function prevCard() {
    const id = session.stack.pop();
    if (!id) return;
    if (session.i > 0) session.i--;
    session.i = Math.max(0, Math.min(session.i, Math.max(0, session.q.length - 1)));
    openCard(id, true);
  }
  function markKnown() {
    if (!state.card) return;
    const r = rec(state.card.id); r.known = 1; r.paused = 0; save();
    hist.push({ id:state.card.id, t:Date.now(), g:4, stage:r.stage, due:0 }); saveHist();
    renderQueue(); renderStats(); nextCard();
  }
  function togglePause() {
    if (!state.card) return;
    const r = rec(state.card.id); r.paused = r.paused ? 0 : 1; save();
    $('mc-stage-hint').textContent = r.paused ? '此卡已暂停复习。' : '已恢复复习。';
    renderQueue(); nextCard();
  }

  /* ---------- study toolbar (Markji 6.1 learning bottom bar) ---------- */
  function renderToolbar() {
    const box = $('mc2-toolbar'); box.replaceChildren();
    const cur = state.card ? rec(state.card.id) : null;
    const add = (txt, fn, on) => {
      const b = document.createElement('button'); b.type = 'button';
      b.className = 'mc-btn mc2-tool' + (on ? ' on' : ''); b.textContent = txt;
      b.addEventListener('click', ev => { ev.stopPropagation(); fn(); }); box.append(b);
    };
    add('← 返回上一张', prevCard);
    add('隐藏答案', hideAnswer);
    if (settings.pad) add('手写板', togglePad);
    if (settings.known) add('标记熟知', markKnown, !!cur?.known);
    if (settings.pause) add('暂停复习', togglePause, !!cur?.paused);
    if (settings.feedback) add('卡片反馈', () => { if (complete()) showGrade(); else revealAll(); });
  }
  function togglePad() {
    const old = $('mc2-pad');
    if (old) { old.remove(); return; }
    const box = document.createElement('div'); box.className = 'mc2-pad'; box.id = 'mc2-pad';
    const cv = document.createElement('canvas'); cv.width = 900; cv.height = 220;
    const bar = document.createElement('div'); bar.className = 'mc2-pad-bar';
    const tip = document.createElement('span'); tip.textContent = '手写检验记忆：按住拖动书写';
    const clr = document.createElement('button'); clr.type = 'button'; clr.className = 'mc-btn'; clr.textContent = '清除';
    bar.append(tip, clr); box.append(cv, bar);
    $('mc2-toolbar').after(box);
    const ctx = cv.getContext('2d'); ctx.lineWidth = 3; ctx.lineCap = 'round'; ctx.strokeStyle = '#47597b';
    let drawing = false;
    const pos = e => { const r = cv.getBoundingClientRect();
      return { x:(e.clientX - r.left) * cv.width / r.width, y:(e.clientY - r.top) * cv.height / r.height }; };
    cv.addEventListener('pointerdown', e => { drawing = true; const p = pos(e); ctx.beginPath(); ctx.moveTo(p.x, p.y); cv.setPointerCapture(e.pointerId); });
    cv.addEventListener('pointermove', e => { if (!drawing) return; const p = pos(e); ctx.lineTo(p.x, p.y); ctx.stroke(); });
    ['pointerup', 'pointercancel'].forEach(t => cv.addEventListener(t, () => { drawing = false; }));
    clr.addEventListener('click', () => ctx.clearRect(0, 0, cv.width, cv.height));
  }

  /* ---------- Kolb four stages (kept, now optional) ---------- */
  const STEPS = [
    { key:'CE', name:'具体经验', prompt:'先看卡面，凭第一反应回想：词义 / 这张知识卡的要点是什么？', action:'我回想过了' },
    { key:'RO', name:'反思观察', prompt:'翻面对照，写下你漏掉或记错的地方。', action:'完成对照' },
    { key:'AC', name:'抽象概念化', prompt:'用一句话归纳成你自己的规则、例句或可用场景。', action:'写下规律' },
    { key:'AE', name:'主动实验', prompt:'说出你会怎么用这个词 / 这张卡（造句、应用到某个项目或场景）。', action:'完成应用' }
  ];
  function buildKolb(c) {
    const steps = $('mc-steps'); steps.replaceChildren();
    $('mc-stage-hint').textContent = 'Kolb 四阶段：CE → RO → AC → AE，完成后自动展开答案并进入反馈。';
    STEPS.forEach((s, i) => {
      const box = document.createElement('div'); box.className = 'mc-step'; box.dataset.step = i;
      const h = document.createElement('h3'); h.textContent = s.key + ' · ' + s.name;
      const p = document.createElement('p'); p.textContent = s.prompt;
      const ta = document.createElement('textarea'); ta.className = 'mc-textarea'; ta.rows = 2;
      ta.placeholder = i === 0 ? '（可不写，先想）' : '写下这一阶段的产出';
      const b = document.createElement('button'); b.type = 'button'; b.className = 'mc-btn'; b.textContent = s.action;
      b.addEventListener('click', () => {
        if (s.key === 'CE' || s.key === 'RO') revealNext();
        if (s.key === 'AC' && ta.value.trim()) {
          rec(c.id).note = ta.value.trim(); save();
          const built = compile(c); state.segs = built.segs; state.allGroups = built.groups; renderBody();
        }
        box.classList.add('done'); b.disabled = true; ta.disabled = true;
        if (i === STEPS.length - 1) revealAll();
        else steps.children[i + 1]?.classList.add('active');
      });
      box.append(h, p, ta, b);
      if (i === 0) box.classList.add('active');
      steps.append(box);
    });
  }

  /* ---------- library / queue / quiz / history ---------- */
  function renderQueue() {
    const q = queue(), box = $('mc-queue');
    $('mc-queue-info').textContent = '到期 ' + q.filter(c => progress[c.id]?.reps > 0).length +
      ' 张 · 新卡 ' + q.filter(c => !progress[c.id]?.reps).length + ' 张 · 含 sl-brain 随机抽查（熟知 / 暂停复习的卡片已移出）';
    box.replaceChildren();
    q.slice(0, 12).forEach(c => {
      const r = progress[c.id] || {};
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'entry-card mc-queue-item'; b.dataset.id = c.id;
      b.innerHTML = '<span class="entry-tag"></span><strong></strong><small></small>';
      b.querySelector('.entry-tag').textContent = c.kind === 'word' ? 'word' : 'sl-brain';
      b.querySelector('strong').textContent = c.front;
      b.querySelector('small').textContent = r.known ? '已标熟知' : r.paused ? '暂停复习'
        : (r.reps ? '第 ' + (r.stage + 1) + ' 阶 · ' + fmtDue(r.due) : '新卡');
      b.addEventListener('click', () => openCard(c.id));
      box.append(b);
    });
    renderStats();
  }
  function renderStats() {
    const seen = all.filter(c => progress[c.id]?.reps > 0);
    const due = seen.filter(c => progress[c.id].due <= Date.now()).length;
    const known = all.filter(c => progress[c.id]?.known).length;
    const paused = all.filter(c => progress[c.id]?.paused).length;
    const today = dayKey(Date.now());
    const todayDone = new Set(hist.filter(h => dayKey(h.t) === today && h.g < 4).map(h => h.id)).size;
    $('mc-stats').textContent = '总卡 ' + all.length + '（单词 ' + D.words.length +
      ' / 知识卡 ' + D.brainCards.length + '）· 已学 ' + seen.length +
      ' · 今日到期 ' + due + ' · 平均阶段 ' +
      (seen.length ? (seen.reduce((s, c) => s + progress[c.id].stage, 0) / seen.length).toFixed(1) : '0') +
      ' · 今日已反馈 ' + todayDone + ' · 熟知 ' + known + ' · 暂停 ' + paused +
      ' · 累计反馈 ' + hist.filter(h => h.g < 4).length;
  }
  function renderHistory(id) {
    const box = $('mc2-history'); if (!box) return;
    const c = byId[id]; if (!c) { box.textContent = '（未选卡片）'; return; }
    const rows = hist.filter(h => h.id === id).slice(-12).reverse();
    const r = progress[id] || {};
    let html = '<p class="mc2-history-head">' + esc(c.front) + ' · 复习 ' + (r.reps || 0) +
      ' 次 · 遗忘 ' + (r.lapses || 0) + ' 次 · 阶段 ' + ((r.stage || 0) + 1) +
      (r.note ? ' · 笔记：' + esc(r.note) : '') + '</p>';
    html += rows.length ? '<ul>' + rows.map(h =>
      '<li>' + new Date(h.t).toLocaleString() + ' · ' +
      (h.g === 4 ? '标记熟知' : h.g === 0 ? '忘记' : h.g === 1 ? '模糊' : h.g === 2 ? '认识' : 'Easy') +
      ' · 阶段 ' + (h.stage + 1) + '</li>').join('') + '</ul>'
      : '<p class="mc2-empty">暂无反馈记录，先在复习页给这张卡一个反馈。</p>';
    box.innerHTML = html;
  }

  /* ---------- stats: curves, retention, calendar, settings ---------- */
  function renderCurves() {
    const box = $('mc2-curves'); if (!box) return;
    const days = [], now = new Date(); now.setHours(0, 0, 0, 0);
    for (let i = 13; i >= 0; i--) {
      const d = new Date(now.getTime() - i * DAY), k = dayKey(d.getTime());
      const hs = hist.filter(h => h.g < 4 && dayKey(h.t) === k);
      days.push({ k, n:hs.length, bad:hs.filter(h => h.g === 0).length,
                  hard:hs.filter(h => h.g === 1).length });
    }
    const withData = days.filter(d => d.n > 0);
    if (!withData.length) { box.innerHTML = '<p class="mc2-empty">暂无反馈数据；完成几次反馈后自动生成遗忘曲线与难度曲线。</p>'; return; }
    const W = 640, H = 150, P = 24;
    const line = (key, color) => {
      const pts = days.map((d, i) => {
        const x = P + i * (W - 2 * P) / 13;
        const v = d.n ? (d[key] / d.n) * 100 : 0;
        return [x, H - P - v / 100 * (H - 2 * P)];
      });
      return '<polyline fill="none" stroke="' + color + '" stroke-width="2" points="' +
        pts.map(p => p[0].toFixed(1) + ',' + p[1].toFixed(1)).join(' ') + '"/>' +
        pts.filter((p, i) => days[i].n).map(p =>
          '<circle cx="' + p[0].toFixed(1) + '" cy="' + p[1].toFixed(1) + '" r="2.5" fill="' + color + '"/>').join('');
    };
    box.innerHTML = '<svg viewBox="0 0 ' + W + ' ' + H + '" class="mc2-svg" role="img" aria-label="近 14 天反馈曲线">' +
      '<line x1="' + P + '" y1="' + (H - P) + '" x2="' + (W - P) + '" y2="' + (H - P) + '" stroke="var(--line)"/>' +
      '<line x1="' + P + '" y1="' + P + '" x2="' + P + '" y2="' + (H - P) + '" stroke="var(--line)"/>' +
      line('bad', 'var(--red)') + line('hard', 'var(--orange)') +
      '</svg><p class="mc2-legend"><span class="mc2-dot mc2-dot-red"></span>忘记占比（遗忘曲线）' +
      '<span class="mc2-dot mc2-dot-orange"></span>模糊占比（难度曲线） · 共 ' +
      withData.reduce((s, d) => s + d.n, 0) + ' 次反馈 · 横轴近 14 天，纵轴 0-100%</p>';
  }
  function renderRetention() {
    const box = $('mc2-retention'); if (!box) return;
    const counts = INTS.map((v, i) => all.filter(c => progress[c.id]?.reps > 0 && progress[c.id].stage === i).length);
    const max = Math.max(1, ...counts);
    box.innerHTML = counts.map((n, i) =>
      '<div class="mc2-bar-row"><span>第 ' + (i + 1) + ' 阶 <small>' + label(INTS[i]) + '</small></span>' +
      '<i style="width:' + (n / max * 100).toFixed(1) + '%"></i><b>' + n + '</b></div>').join('');
  }
  function renderCalendar() {
    const box = $('mc2-calendar'); if (!box) return;
    const now = new Date(); now.setHours(0, 0, 0, 0);
    let cells = '';
    for (let i = 34; i >= 0; i--) {
      const t = now.getTime() - i * DAY, k = dayKey(t);
      const n = hist.filter(h => dayKey(h.t) === k).length;
      cells += '<span class="mc2-day' + (n ? ' on' : '') + '" title="' + k + ' · ' + n +
        ' 次反馈">' + new Date(t).getDate() + '</span>';
    }
    box.innerHTML = cells + '<p class="mc2-empty">近 35 天 · 高亮格为有反馈记录的日子</p>';
  }
  function renderSettings() {
    const box = $('mc2-settings'); if (!box) return; box.replaceChildren();
    [['feedback', '卡片反馈'], ['pad', '手写板'], ['known', '标记熟知'], ['pause', '暂停复习']].forEach(([k, txt]) => {
      const lab = document.createElement('label'); lab.className = 'mc2-setting';
      const cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = !!settings[k];
      cb.addEventListener('change', () => { settings[k] = cb.checked; saveSettings(); renderToolbar(); });
      lab.append(cb, document.createTextNode(txt)); box.append(lab);
    });
    const p = document.createElement('p'); p.className = 'mc2-empty';
    p.textContent = '固定显示：返回上一张、隐藏答案；快捷键：空格=显示答案，A=查看答案，H=隐藏答案，1/2/3=忘记/模糊/认识，←=上一张。';
    box.append(p);
  }

  /* ---------- views, keys, legacy blocks ---------- */
  function switchView(v) {
    ['study', 'library', 'stats'].forEach(x => { $('mc2-view-' + x).hidden = x !== v; });
    document.querySelectorAll('.mc2-tab').forEach(b => {
      const on = b.dataset.view === v;
      b.classList.toggle('active', on); b.setAttribute('aria-selected', String(on));
    });
    if (v === 'stats') { renderStats(); renderCurves(); renderRetention(); renderCalendar(); renderSettings(); }
    if (v === 'library') { renderQueue(); renderHistory(state.card?.id); }
  }
  document.querySelectorAll('.mc2-tab').forEach(b =>
    b.addEventListener('click', () => switchView(b.dataset.view)));

  $('mc2-card').addEventListener('click', revealNext);
  $('mc2-show-all').addEventListener('click', revealAll);
  document.addEventListener('keydown', e => {
    const tag = (e.target && e.target.tagName || '').toLowerCase();
    if (tag === 'textarea' || tag === 'input' || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); revealNext(); }
    else if (e.key === 'a' || e.key === 'A') revealAll();
    else if (e.key === 'h' || e.key === 'H') hideAnswer();
    else if (e.key === 'ArrowLeft') prevCard();
    else if (['1', '2', '3'].indexOf(e.key) >= 0 && !$('mc-grade').hidden) grade(Number(e.key) - 1);
  });

  $('mc-test-start').addEventListener('click', () => {
    const box = $('mc-test'); box.replaceChildren();
    shuffled(all).slice(0, 5).forEach((c, i) => {
      const row = document.createElement('div'); row.className = 'mc-test-row';
      const lab = document.createElement('span'); lab.textContent = (i + 1) + '. ' + c.front;
      row.append(lab);
      [['记得', 2], ['模糊', 1], ['忘了', 0]].forEach(([txt, v]) => {
        const b = document.createElement('button'); b.type = 'button'; b.className = 'mc-btn'; b.textContent = txt;
        b.addEventListener('click', () => {
          const r = rec(c.id);
          r.reps = (r.reps || 0) + 1; r.last = Date.now();
          if (v === 0) { r.stage = 0; r.lapses++; r.due = Date.now() + 10 * 60000; }
          else { r.stage = Math.min(INTS.length - 1, r.stage + (v === 2 ? 1 : 0)); r.due = Date.now() + (INTS[r.stage] || 1) * DAY; }
          save();
          hist.push({ id:c.id, t:Date.now(), g:v, stage:r.stage, due:r.due }); saveHist();
          row.querySelectorAll('button').forEach(x => x.disabled = true);
          row.classList.add('answered'); renderQueue(); renderStats(); renderHistory(c.id);
        });
        row.append(b);
      });
      box.append(row);
    });
  });

  const today = new Date().toISOString().slice(0, 10);
  $('mc-compress').value = (load(CKEY, {}))[today] || '';
  $('mc-compress-save').addEventListener('click', () => {
    const o = load(CKEY, {}); o[today] = $('mc-compress').value.trim();
    localStorage.setItem(CKEY, JSON.stringify(o));
    $('mc-compress-status').textContent = '已保存今日压缩卡；反馈循环完成。';
  });
  $('mc-reset').addEventListener('click', () => {
    if (!confirm('清空全部复习进度与记忆历史？')) return;
    progress = {}; hist = []; save(); saveHist();
    session = { q:queue(), i:0, done:0, stack:[] };
    renderProgress(); renderQueue(); renderStats(); renderCurves(); renderRetention(); renderCalendar();
    if (session.q.length) openCard(session.q[0].id, true);
  });
  $('mc-generated').textContent = '生成于 ' + (D.generatedAt || '').slice(0, 16).replace('T', ' ');
  $('mc2-date').textContent = new Date().toLocaleDateString('zh-CN', { month:'long', day:'numeric', weekday:'long' });

  /* ---------- live sl-brain card pool (same-origin /api/call bridge) ----------
   * The Caddy site proxies /api/call to the sl-brain backend, so the page reads
   * the card pool without CORS. Read-only: card_list + card_get, never writes. */
  function brainCall(op, params) {
    return fetch('/api/call', { method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({ op, params, agent:'cards' }) }).then(r => {
        if (!r.ok) throw new Error(op + ' HTTP ' + r.status);
        return r.json();
      });
  }
  function plainBody(body) {
    return String(body || '').replace(/^>.*?\[!.*?\].*$/gm, '')
      .replace(/^[#>\-*]+\s*/gm, '').replace(/\[\[(.*?)\]\]/g, '$1')
      .replace(/\s+/g, ' ').trim().slice(0, 320);
  }
  function cardSections(body) {
    const out = { claim:'', evidence:'', links:[], sources:'' };
    let cur = null;
    String(body || '').split('\n').forEach(line => {
      if (line.startsWith('## ')) {
        const h = line.slice(3).trim();
        cur = h === '证据' ? 'evidence' : (h === '关联' || h === '产出知识卡') ? 'links'
            : h === '来源' ? 'sources' : null;
        return;
      }
      if (/^>\s*\[!/.test(line)) return;
      const m = line.match(/^>\s*(.+)$/);
      if (m && !out.claim) out.claim = m[1].trim();
      if (cur === 'evidence' && /^\s*-\s/.test(line)) out.evidence += line.replace(/^\s*-\s*/, '') + '\n';
      else if (cur === 'links') {
        const re = /\[\[(.*?)\]\]/g; let x;
        while ((x = re.exec(line))) out.links.push(x[1]);
      } else if (cur === 'sources' && line.trim())
        out.sources += line.trim().replace(/^-\s*/, '').replace(/`/g, '') + '\n';
    });
    out.evidence = out.evidence.replace(/\[\[(.*?)\]\]/g, '$1').trim().slice(0, 500);
    out.sources = out.sources.trim().slice(0, 240);
    out.links = out.links.slice(0, 4);
    return out;
  }
  function metaShort(c) {
    return [['类型','type'],['立场','stance'],['置信','confidence'],['半衰期','half_life_days'],
            ['更新','updated'],['标签','key']]
      .map(([l, k]) => c[k] ? l + ' ' + String(c[k]).slice(0, 60) : '')
      .filter(Boolean).join(' · ');
  }
  function toCard(c, body) {
    const front = c.aspect || c.title || c.id;
    const sec = cardSections(body), back = plainBody(body) || front;
    let claim = sec.claim || back;
    if (claim === front) claim = back;
    return { id:'b:' + c.id, kind:'brain', front, back, title:c.title || front,
      tags:c.key || '', claim, evidence:sec.evidence,
      links:sec.links.map(ref => {
        const m = ref.match(/[kse]-[0-9a-f]{8,}/);
        return '[Card#ID/' + (m ? m[0] : 'ref') + '#' + ref.slice(0, 60) + ']';
      }), sources:sec.sources, metaShort:metaShort(c), bodyHash:c.body_hash || '' };
  }
  async function fetchPool() {
    const l = await brainCall('card_list', { limit:500 });
    const list = Array.isArray(l.cards) ? l.cards : [], out = [];
    for (let i = 0; i < list.length; i += 6) {
      const got = await Promise.all(list.slice(i, i + 6).map(async c => {
        let body = '';
        try { const g = await brainCall('card_get', { id:c.id }); body = g.body || ''; } catch (e) {}
        return toCard(c, body);
      }));
      out.push(...got);
    }
    return out;
  }
  const poolSig = cards => (cards || []).map(c => c.id + ':' + (c.bodyHash || '')).join('|');
  const currentView = () => document.querySelector('.mc2-tab.active')?.dataset.view || 'study';
  function renderAll() {
    renderProgress(); renderQueue(); renderStats(); renderCurves(); renderRetention();
    renderCalendar(); renderSettings(); renderToolbar();
  }
  function poolText(label, n, at) {
    $('mc2-pool-text').textContent = '卡片池：' + label + ' · sl-brain ' + n + ' 张' +
      (at ? ' · ' + new Date(at).toLocaleTimeString('zh-CN', { hour:'2-digit', minute:'2-digit' }) : '');
  }
  function applyPool(cards, label, at) {
    const view = currentView(), keep = state.card ? state.card.id : null;
    D.brainCards = cards; buildIndex();
    let q = queue();
    if (keep && byId[keep]) q = [byId[keep]].concat(q.filter(c => c.id !== keep)).slice(0, 20);
    session = { q, i:0, done:0, stack:[] };
    renderAll();
    if (q.length) openCard(q[0].id, true);
    switchView(view);
    poolText(label, cards.length, at);
  }
  let syncing = false, lastSync = 0, retryTimer = null;
  async function syncPool(force) {
    if (syncing) return;
    syncing = true;
    const btn = $('mc2-pool-refresh'); btn.disabled = true;
    $('mc2-pool-text').textContent = '卡片池：正在对接 sl-brain…';
    try {
      const cards = await fetchPool();
      if (!cards.length) throw new Error('卡片池为空');
      lastSync = Date.now();
      localStorage.setItem(POOL, JSON.stringify({ at:lastSync, cards }));
      if (poolSig(cards) !== poolSig(D.brainCards) || force) applyPool(cards, '已自动对接', lastSync);
      else poolText('已自动对接', cards.length, lastSync);
    } catch (e) {
      poolText('离线快照（' + e.message + '）', D.brainCards.length, 0);
      // backend is not always resident: retry automatically when it comes back
      clearTimeout(retryTimer);
      retryTimer = setTimeout(() => { if (document.visibilityState === 'visible') syncPool(); }, 30000);
    } finally { syncing = false; btn.disabled = false; }
  }
  $('mc2-pool-refresh').addEventListener('click', () => syncPool(true));

  // Boot: local cache or generated snapshot first, then live pool sync.
  const cached = load(POOL, null);
  if (cached && Array.isArray(cached.cards) && cached.cards.length && Date.now() - cached.at < POOL_TTL) {
    applyPool(cached.cards, '本地缓存', cached.at);
  } else {
    poolText('离线快照', D.brainCards.length, 0);
    session.q = queue(); renderAll();
    if (session.q.length) openCard(session.q[0].id, true);
  }
  syncPool();
  setInterval(() => { if (document.visibilityState === 'visible') syncPool(); }, POLL);
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible' && Date.now() - lastSync > POOL_TTL) syncPool();
  });
})();
"""

if __name__ == "__main__":
    raise SystemExit(main())
