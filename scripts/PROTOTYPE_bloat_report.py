#!/usr/bin/env python3
"""PROTOTYPE（使い捨て）: リポジトリ肥大の棚卸しレポート。

問い: どの指標が実際にシグナルとして有用か。実データで見て判断する。
使い方: python3 scripts/PROTOTYPE_bloat_report.py [--days 30]
永続化なし・テストなし。結論が出たら捨てる。
"""
import re, subprocess, sys, collections
from pathlib import Path

ROOT = Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip())
DAYS = int(sys.argv[sys.argv.index("--days") + 1]) if "--days" in sys.argv else 30

def sh(*a):
    return subprocess.check_output(a, cwd=ROOT, text=True, errors="replace")

def rel(p): return str(p.relative_to(ROOT))

skills = sorted((ROOT / "plugins").glob("*/skills/**/*.md"))
hooks = sorted(p for p in (ROOT / "plugins").glob("*/hooks/**/*") if p.is_file())
decisions = sorted((ROOT / "docs/decisions").glob("0*.md"))
research = sorted((ROOT / "docs/research").glob("*.md"))
agents_docs = sorted((ROOT / "docs/agents").glob("*.md"))

def h(t): print(f"\n{'='*70}\n{t}\n{'='*70}")

# ---- 1. 文脈に載るもののサイズ ----
h("1. 文脈に載るもの: 手順書 + hook（バイト）")
rows = [(p.stat().st_size, rel(p)) for p in skills + hooks]
tot = sum(r[0] for r in rows)
print(f"合計 {tot:,} B（手順書 {sum(p.stat().st_size for p in skills):,} / hook {sum(p.stat().st_size for p in hooks):,}）")
for s, n in sorted(rows, reverse=True)[:8]:
    print(f"  {s:>8,} B {s*100//tot:>3}%  {n}")

# ---- 2. churn: 追加/削除比 ----
h(f"2. 直近 {DAYS} 日の手順書の churn（追加行 / 削除行）")
out = sh("git", "log", f"--since={DAYS} days ago", "--numstat", "--format=", "--",
         "plugins/*/skills/*", "plugins/*/hooks/*")
add = collections.Counter(); dele = collections.Counter()
for l in out.splitlines():
    parts = l.split("\t")
    if len(parts) == 3 and parts[0].isdigit():
        add[parts[2]] += int(parts[0]); dele[parts[2]] += int(parts[1])
ta, td = sum(add.values()), sum(dele.values())
print(f"合計 +{ta} / -{td}  → 純増 {ta-td:+d}  削除率 {td*100//max(ta,1)}%")
for f, a in add.most_common(6):
    print(f"  +{a:<5} -{dele[f]:<5} 純増{a-dele[f]:+d}  {f}")
commits = sh("git", "log", f"--since={DAYS} days ago", "--format=%s", "--", "plugins/*/skills/*").splitlines()
print(f"手順書に触れたコミット {len(commits)} 件")

# ---- 3. 重複 ----
h("3. 重複: 2 ファイル以上に現れる長い行（手順書 + docs/agents）")
def norm(l): return re.sub(r"\s+", " ", l.strip(" -*>`|"))
seen = collections.defaultdict(set)
for p in skills + agents_docs:
    in_code = False
    for l in p.read_text(errors="replace").splitlines():
        if l.strip().startswith("```"): in_code = not in_code; continue
        n = norm(l)
        if len(n) >= 40 and not n.startswith("#"):
            seen[n].add(rel(p))
dups = [(n, fs) for n, fs in seen.items() if len(fs) >= 2]
print(f"重複行 {len(dups)} 件 / 重複文字数 {sum(len(n)*(len(fs)-1) for n,fs in dups):,}")
for n, fs in sorted(dups, key=lambda x: -len(x[0]))[:5]:
    print(f"  [{len(fs)}箇所] {n[:70]}…")
# 「<根>」定義のような段落コピーを見る簡易版: 先頭 60 文字が同じ行
pref = collections.defaultdict(set)
for p in skills:
    for l in p.read_text(errors="replace").splitlines():
        n = norm(l)
        if len(n) >= 80: pref[n[:60]].add(rel(p))
near = [(k, fs) for k, fs in pref.items() if len(fs) >= 2]
print(f"先頭60字が同じ長い行（言い換え写しの疑い）{len(near)} 件")
for k, fs in near[:4]: print(f"  [{len(fs)}箇所] {k}…")

# ---- 4. 参照の死活 ----
h("4. 参照の死活: 手順書内のパス・判断番号")
dead = []
decnums = {d.name[:4] for d in decisions}
for p in skills + agents_docs:
    txt = p.read_text(errors="replace")
    for m in re.finditer(r"\]\(([^)#\s]+?)(?:#[^)]*)?\)", txt):
        t = m.group(1)
        if "://" in t or t.startswith("mailto"): continue
        if not (p.parent / t).exists(): dead.append((rel(p), f"link {t}"))
    for m in re.finditer(r"`((?:plugins|scripts|docs|tests|lib)/[\w./\-<>*]+)`", txt):
        t = m.group(1)
        if any(c in t for c in "<>*"): continue
        if not (ROOT / t).exists(): dead.append((rel(p), f"path {t}"))
    for m in re.finditer(r"判断\s*(\d{4})", txt):
        if m.group(1) not in decnums: dead.append((rel(p), f"判断{m.group(1)}"))
print(f"切れた参照 {len(dead)} 件")
for f, t in dead[:10]: print(f"  {f}: {t}")

# ---- 5. 寿命: research / 判断記録 ----
h("5. 寿命: research の被参照数 / 判断の改訂注記")
corpus = {rel(p): p.read_text(errors="replace") for p in skills + decisions + agents_docs + [ROOT/"README.md"]}
print("research（被参照数 = 手順書・判断・README からの言及ファイル数）")
for r in research:
    refs = sum(1 for k, t in corpus.items() if r.name in t)
    last = sh("git", "log", "-1", "--format=%cs", "--", rel(r)).strip()
    print(f"  {r.stat().st_size:>7,} B  被参照 {refs}  最終更新 {last}  {r.name}")
print("判断記録: 冒頭に改訂注記（> …）があるもの / 被参照数")
for d in decisions:
    txt = d.read_text(errors="replace")
    note = any(l.startswith(">") for l in txt.splitlines()[:4])
    refs = sum(1 for k, t in corpus.items() if d.name[:4] in t and k != rel(d))
    flag = "改訂注記あり" if note else ""
    if note or refs == 0: print(f"  {d.name[:48]:<48} 被参照 {refs:>2} {flag}")

# ---- 6. 推移（日ごとの最終コミット時点のサイズ）----
h("6. 推移: 日ごとの最終コミット時点（バイト）")
log = sh("git", "log", "--first-parent", "--format=%H %cs").splitlines()
byday = {}
for l in log:  # 新しい順。最初に出たものがその日の最終コミット
    sha, day = l.split()
    byday.setdefault(day, sha)
def sizes(sha):
    c = dict(skills=0, hooks=0, research=0, decisions=0, ndec=0, tests=0)
    for l in sh("git", "ls-tree", "-r", "-l", sha).splitlines():
        meta, path = l.split("\t", 1)
        size = int(meta.split()[3]) if meta.split()[3].isdigit() else 0
        if re.match(r"plugins/[^/]+/skills/.*\.md$", path): c["skills"] += size
        elif re.match(r"plugins/[^/]+/hooks/", path): c["hooks"] += size
        elif path.startswith("docs/research/"): c["research"] += size
        elif re.match(r"docs/decisions/0", path): c["decisions"] += size; c["ndec"] += 1
        elif path.startswith("tests/"): c["tests"] += size
    return c
print(f"{'日付':<11}{'手順書':>9}{'hook':>8}{'文脈計':>9}{'research':>10}{'判断(本)':>11}{'tests':>9}")
prev = None
for day in sorted(byday):
    c = sizes(byday[day]); ctx = c["skills"] + c["hooks"]
    d = "" if prev is None else f" ({ctx-prev:+,})"
    print(f"{day:<11}{c['skills']:>9,}{c['hooks']:>8,}{ctx:>9,}{c['research']:>10,}{c['decisions']:>8,}({c['ndec']:>2}){c['tests']:>9,}{d}")
    prev = ctx
