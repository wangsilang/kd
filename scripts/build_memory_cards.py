#!/usr/bin/env python3
"""Build a self-contained local memory-card page (no flomo push).

Sources:
  * D:/Daily/kd_*.txt  - one queried word per line; one card per word.
  * sl-brain /api/call - card_list + card_get for random knowledge-card quizzes.

Outputs (next to --out):
  * memory-cards.html       (shell, no inline scripts)
  * memory-cards-data.js    (window.MC_DATA = {...})
  * memory-cards.js         (Kolb x forgetting-cycle learning loop)
  * wtfm.css                (copied from the shared wtfm stylesheet)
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


def collect_words(daily: Path, cache_db: Path) -> list[dict]:
    """Historical words: the kd cache DB (all past queries, with definitions)
    plus any D:/Daily/kd_*.txt logs. Most recently queried first."""
    words: list[dict] = []
    seen: set[str] = set()

    def add(front: str, back: str = "", ts: str = "") -> None:
        w = str(front or "").strip()
        if not w or w.startswith("#") or w.lower() == "exit" or w.lower() in seen:
            return
        seen.add(w.lower())
        words.append({"front": w, "back": back[:300], "ts": ts})

    if cache_db.is_file():
        try:
            con = sqlite3.connect("file:" + cache_db.as_posix() + "?mode=ro", uri=True)
            for table in ("en", "ch"):
                for q, detail, ts in con.execute(
                        f"select query, detail, update_time from {table} order by update_time desc"):
                    back = ""
                    try:
                        obj = json.loads(zlib.decompress(detail).decode("utf-8"))
                        para = " ".join(str(x) for x in (obj.get("para") or []))
                        pron = obj.get("pron") or {}
                        p = " / ".join(f"{k}:{v}" for k, v in pron.items() if v)
                        back = (p + "  " + para).strip()
                    except Exception:
                        pass
                    add(q, back, str(ts or ""))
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


def collect_brain_cards(limit: int = 40) -> list[dict]:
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
        back = ""
        try:
            got = brain_call("card_get", {"id": cid})
            back = plain((got.get("body") or "")) or plain(str(got.get("meta") or ""))
        except Exception:
            pass
        if not back:
            back = "（此卡仅有标题：请回到 sl-brain 查看正文）"
        out.append({"id": "b:" + cid, "kind": "brain", "front": front,
                    "back": back, "title": c.get("title") or front,
                    "tags": c.get("key") or ""})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--daily-dir", default="D:/Daily")
    ap.add_argument("--cache-db", default=str(CACHE_DB))
    ap.add_argument("--out", default="D:/MySrc/kdict/web/memory-cards.html")
    ap.add_argument("--brain-limit", type=int, default=500)
    args = ap.parse_args()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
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
</head><body class="page">
<div class="page-top"><h1>记忆卡片</h1><p>一个单词一张卡；Kolb 四阶段 × 记忆曲线，另随机抽查 sl-brain 知识卡。</p></div>
<main class="page-main">
<section class="entry-section"><div class="section-title-row"><div><h2>今日路径</h2><p id="mc-queue-info">正在生成队列…</p></div></div>
  <div id="mc-queue" class="entry-grid"></div></section>
<section class="entry-section"><div class="section-title-row"><div><h2>入口测验</h2><p>先考再学：随机 5 张，凭第一反应自评。</p></div></div>
  <button type="button" id="mc-test-start" class="mc-btn">开始 5 题测验</button>
  <div id="mc-test" class="mc-test"></div></section>
<section class="entry-section"><div class="section-title-row"><div><h2>卡片舞台 · Kolb 四阶段</h2><p id="mc-stage-hint">从今日路径选一张卡开始。</p></div></div>
  <div id="mc-card" class="mc-card"><span class="mc-tag" id="mc-card-tag">—</span>
    <h3 id="mc-card-front">（未选卡片）</h3><p id="mc-card-back" hidden></p></div>
  <div id="mc-steps" class="mc-steps"></div>
  <div id="mc-grade" class="mc-grade" hidden></div></section>
<section class="entry-section"><div class="section-title-row"><div><h2>今日压缩卡</h2><p>用一句话写下今天最值得带走的规律，写完即完成反馈循环。</p></div></div>
  <textarea id="mc-compress" class="mc-textarea" rows="3" placeholder="例如：Kolb 的 AC 阶段才是把单词变成自己规则的一步"></textarea>
  <button type="button" id="mc-compress-save" class="mc-btn">保存压缩卡</button>
  <p id="mc-compress-status" class="mc-status" role="status" aria-live="polite"></p></section>
<section class="entry-section"><div class="section-title-row"><div><h2>反馈与统计</h2><p id="mc-stats">—</p></div></div>
  <button type="button" id="mc-reset" class="mc-btn">清空复习进度</button></section>
</main>
<footer class="beian"><span>Local memory cards · no cloud push</span><span id="mc-generated"></span></footer>
<script src="memory-cards-data.js" defer></script>
<script src="memory-cards.js" defer></script>
</body></html>
"""

JS = r"""/* Kolb's Learning Cycle (CE/RO/AC/AE) x Ebbinghaus forgetting curve.
 * Four elements: one path (today's queue), one test (entry quiz),
 * one compression (daily card), one feedback loop (grade -> schedule). */
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const D = window.MC_DATA || { words: [], brainCards: [], intervals: [0,1,2,4,7,15,30] };
  const KEY = 'mc-progress-v1', CKEY = 'mc-compress-v1';
  const DAY = 86400000;
  const all = [].concat(
    D.words.map(w => typeof w === 'string'
      ? { id:'w:'+w.toLowerCase(), kind:'word', front:w, back:'', title:w }
      : { id:'w:'+String(w.front||'').toLowerCase(), kind:'word', front:w.front, back:w.back||'', title:w.front }),
    D.brainCards.map(c => ({ id:c.id, kind:c.kind, front:c.front, back:c.back, title:c.title })));
  const byId = Object.fromEntries(all.map(c => [c.id, c]));
  let progress = {};
  try { progress = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) {}
  const save = () => localStorage.setItem(KEY, JSON.stringify(progress));
  const rec = id => progress[id] || (progress[id] = { stage:0, due:0, reps:0, lapses:0, last:0 });
  const fmtDue = t => t <= Date.now() ? '到期' : new Date(t).toLocaleDateString();
  const shuffled = a => a.slice().sort(() => Math.random() - 0.5);

  function queue() {
    const now = Date.now();
    const due = all.filter(c => (progress[c.id]?.due || 0) <= now && progress[c.id]?.reps > 0);
    const fresh = all.filter(c => !progress[c.id] || !progress[c.id].reps);
    const quiz = shuffled(D.brainCards).slice(0, 3).map(c => byId[c.id]).filter(Boolean);
    return shuffled(due).concat(shuffled(fresh).slice(0, 10), quiz)
      .filter((c, i, a) => c && a.findIndex(x => x.id === c.id) === i).slice(0, 20);
  }

  function renderQueue() {
    const q = queue(), box = $('mc-queue');
    $('mc-queue-info').textContent = '到期 ' + q.filter(c => progress[c.id]?.reps > 0).length +
      ' 张 · 新卡 ' + q.filter(c => !progress[c.id]?.reps).length + ' 张 · 含 sl-brain 随机抽查';
    box.replaceChildren();
    q.slice(0, 12).forEach(c => {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'entry-card mc-queue-item';
      b.dataset.id = c.id;
      b.innerHTML = '<span class="entry-tag"></span><strong></strong><small></small>';
      b.querySelector('.entry-tag').textContent = c.kind === 'word' ? 'word' : 'sl-brain';
      b.querySelector('strong').textContent = c.front;
      b.querySelector('small').textContent = progress[c.id]?.reps
        ? ('第 ' + (progress[c.id].stage + 1) + ' 阶 · ' + fmtDue(progress[c.id].due)) : '新卡';
      b.addEventListener('click', () => openCard(c.id));
      box.append(b);
    });
    renderStats();
  }

  function renderStats() {
    const seen = all.filter(c => progress[c.id]?.reps > 0);
    const due = seen.filter(c => progress[c.id].due <= Date.now()).length;
    $('mc-stats').textContent = '总卡 ' + all.length + '（单词 ' + D.words.length +
      ' / 知识卡 ' + D.brainCards.length + '）· 已学 ' + seen.length +
      ' · 今日到期 ' + due + ' · 平均阶段 ' +
      (seen.length ? (seen.reduce((s,c) => s + progress[c.id].stage, 0) / seen.length).toFixed(1) : '0');
  }

  function grade(id, g) {  // 0 Again, 1 Hard, 2 Good, 3 Easy
    const r = rec(id), ints = D.intervals;
    if (g === 0) { r.stage = 0; r.lapses++; r.due = Date.now() + 10*60000; }
    else {
      r.stage = Math.min(ints.length - 1, r.stage + (g === 3 ? 2 : g === 2 ? 1 : 0));
      r.due = Date.now() + (ints[r.stage] || 1) * DAY;
    }
    r.reps++; r.last = Date.now(); save();
    $('mc-grade').hidden = true;
    $('mc-stage-hint').textContent = '已排入 ' + fmtDue(r.due) + '，继续下一张。';
    renderQueue();
  }

  const STEPS = [
    { key:'CE', name:'具体经验', prompt:'先看卡面，凭第一反应回想：词义 / 这张知识卡的要点是什么？', action:'我回想过了' },
    { key:'RO', name:'反思观察', prompt:'翻面对照，写下你漏掉或记错的地方。', action:'完成对照' },
    { key:'AC', name:'抽象概念化', prompt:'用一句话归纳成你自己的规则、例句或可用场景。', action:'写下规律' },
    { key:'AE', name:'主动实验', prompt:'说出你会怎么用这个词 / 这张卡（造句、应用到某个项目或场景）。', action:'完成应用' }
  ];

  function openCard(id) {
    const c = byId[id]; if (!c) return;
    $('mc-card-tag').textContent = c.kind === 'word' ? 'word' : 'sl-brain 抽查';
    $('mc-card-front').textContent = c.front;
    $('mc-card-back').textContent = c.back || '（单词卡无内置释义：在 AC 阶段写下你自己的理解，作为翻面内容）';
    $('mc-card-back').hidden = true;
    $('mc-grade').hidden = true;
    const steps = $('mc-steps'); steps.replaceChildren();
    $('mc-stage-hint').textContent = 'Kolb 四阶段：CE → RO → AC → AE，完成后自评排入记忆曲线。';
    STEPS.forEach((s, i) => {
      const box = document.createElement('div');
      box.className = 'mc-step'; box.dataset.step = i;
      const h = document.createElement('h3'); h.textContent = s.key + ' · ' + s.name;
      const p = document.createElement('p'); p.textContent = s.prompt;
      const ta = document.createElement('textarea'); ta.className = 'mc-textarea'; ta.rows = 2;
      ta.placeholder = i === 0 ? '（可不写，先想）' : '写下这一阶段的产出';
      const b = document.createElement('button'); b.type='button'; b.className='mc-btn'; b.textContent = s.action;
      b.addEventListener('click', () => {
        if (s.key === 'CE' || s.key === 'RO') $('mc-card-back').hidden = false;
        if (s.key === 'AC' && ta.value.trim()) {
          const r = rec(c.id); r.note = ta.value.trim(); save();
          if (c.kind === 'word') $('mc-card-back').textContent =
            (c.back ? c.back + '\n\n' : '') + '我的理解：' + r.note;
        }
        box.classList.add('done'); b.disabled = true; ta.disabled = true;
        if (i === STEPS.length - 1) showGrade(c.id);
        else steps.children[i+1]?.classList.add('active');
      });
      box.append(h, p, ta, b);
      if (i === 0) box.classList.add('active');
      steps.append(box);
    });
    $('mc-card').scrollIntoView({ behavior:'smooth', block:'center' });
  }

  function showGrade(id) {
    const g = $('mc-grade'); g.hidden = false; g.replaceChildren();
    const t = document.createElement('p'); t.textContent = '反馈循环：这次掌握得如何？（决定下次复习间隔）';
    g.append(t);
    [['Again',0],['Hard',1],['Good',2],['Easy',3]].forEach(([label,val]) => {
      const b = document.createElement('button'); b.type='button'; b.className='mc-btn'; b.textContent = label;
      b.addEventListener('click', () => grade(id, val)); g.append(b);
    });
  }

  $('mc-test-start').addEventListener('click', () => {
    const box = $('mc-test'); box.replaceChildren();
    const picks = shuffled(all).slice(0, 5);
    picks.forEach((c, i) => {
      const row = document.createElement('div'); row.className = 'mc-test-row';
      const label = document.createElement('span'); label.textContent = (i+1) + '. ' + c.front;
      row.append(label);
      [['记得',2],['模糊',1],['忘了',0]].forEach(([txt,v]) => {
        const b = document.createElement('button'); b.type='button'; b.className='mc-btn'; b.textContent = txt;
        b.addEventListener('click', () => {
          const r = rec(c.id);
          r.reps = (r.reps||0) + 1; r.last = Date.now();
          if (v === 0) { r.stage=0; r.lapses++; r.due = Date.now()+10*60000; }
          else { r.stage = Math.min(D.intervals.length-1, r.stage + (v===2?1:0)); r.due = Date.now() + (D.intervals[r.stage]||1)*DAY; }
          save(); row.querySelectorAll('button').forEach(x => x.disabled = true);
          row.classList.add('answered'); renderQueue();
        });
        row.append(b);
      });
      box.append(row);
    });
  });

  const today = new Date().toISOString().slice(0,10);
  $('mc-compress').value = (JSON.parse(localStorage.getItem(CKEY) || '{}'))[today] || '';
  $('mc-compress-save').addEventListener('click', () => {
    const o = JSON.parse(localStorage.getItem(CKEY) || '{}');
    o[today] = $('mc-compress').value.trim();
    localStorage.setItem(CKEY, JSON.stringify(o));
    $('mc-compress-status').textContent = '已保存今日压缩卡；反馈循环完成。';
  });
  $('mc-reset').addEventListener('click', () => {
    if (!confirm('清空全部复习进度？')) return;
    progress = {}; save(); renderQueue();
  });
  $('mc-generated').textContent = '生成于 ' + (D.generatedAt || '').slice(0,16).replace('T',' ');
  renderQueue();
})();
"""

if __name__ == "__main__":
    raise SystemExit(main())
