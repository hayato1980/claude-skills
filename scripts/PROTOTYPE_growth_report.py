#!/usr/bin/env python3
"""PROTOTYPE（使い捨て）: 肥大の時系列レポート（Markdown を標準出力へ）。

角度: 種類別 / ディレクトリ別 / ソース（コード・コメント）。週次の最終コミットで集計し、
閾値ルールで「どこが問題か」を定型文にする。閾値は仮（THRESHOLDS）。
使い方: python3 scripts/PROTOTYPE_growth_report.py [--weeks 8] [--repo PATH]
"""
import re, subprocess, sys, collections
from pathlib import Path
from datetime import date

def _arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
ROOT = Path(subprocess.check_output(["git", "-C", _arg("--repo", "."), "rev-parse", "--show-toplevel"], text=True).strip())
WEEKS = int(sys.argv[sys.argv.index("--weeks") + 1]) if "--weeks" in sys.argv else 8

# 仮の閾値。運用で決める。
T = dict(
    context_budget=150_000,   # 文脈に載る量（手順書+hook）の予算 B
    single_file_share=0.25,   # 1 ファイルが文脈量に占める上限
    single_file_max=30_000,   # 文脈に載る 1 ファイルの上限 B
    growth_4w=0.30,           # 直近 4 週の成長率がこれを超えたら要注意
    comment_ratio=0.25,       # ソースのコメント率の上限
    test_to_src=2.0,          # テスト行 / ソース行
    delete_ratio=0.30,        # 文脈に載るものへの追加に対する削除の下限
    orphan_research=0.5,      # 被参照 0 の research の割合
)

def sh(*a):
    return subprocess.check_output(a, cwd=ROOT, text=True, errors="replace")

AGENT_DIRS = r"(skills|agents|commands)"
def classify(path):
    p = path.split("/")
    base = p[-1]
    if re.search(r"(^|/)(CLAUDE|AGENTS)\.md$", path) or re.match(rf"(\.claude|plugins/[^/]+)/{AGENT_DIRS}/.*\.md$", path): kind = "手順書"
    elif re.match(r"(\.claude|plugins/[^/]+)/hooks/|hooks/", path): kind = "hook"
    elif p[0] in ("tests", "test") or "/tests/" in path or re.match(r"test_.*\.py$|.*_test\.py$", base): kind = "テスト"
    elif re.match(r"docs/(decisions|adr)/", path): kind = "判断記録"
    elif path.startswith("docs/research/"): kind = "research"
    elif path.startswith("docs/") or (len(p) == 1 and path.endswith(".md")): kind = "docs他"
    elif path.endswith((".md", ".rst")): kind = "docs他"
    elif path.endswith((".csv", ".tsv", ".parquet", ".jsonl", ".txt", ".pkl")): kind = "データ"
    elif path.endswith((".py", ".sh", ".bash", ".tf", ".bicep", ".sql", ".js", ".ts", ".go", ".rs")): kind = "ソース"
    else: kind = "設定・他"
    d = "/".join(p[:3]) if p[0] in ("plugins", ".claude") and len(p) > 3 else "/".join(p[:2]) if len(p) > 2 else p[0]
    return kind, d

CONTEXT = {"手順書", "hook"}

_cache = {}
SRC_EXT = (".py", ".sh", ".bash")
def _count(raw, path):
    txt = raw.decode("utf-8", "replace"); lines = txt.splitlines()
    code = com = blank = 0
    if path.endswith(SRC_EXT):
        in_doc = False
        for i, l in enumerate(lines):
            s = l.strip()
            if not s: blank += 1; continue
            if path.endswith(".py"):
                n = s.count('"""') + s.count("'''")
                if in_doc: com += 1; in_doc = (n % 2 == 0); continue
                if n:
                    com += 1
                    if n % 2 == 1: in_doc = True
                    continue
            if s.startswith("#") and not (i == 0 and s.startswith("#!")): com += 1
            else: code += 1
    else:
        blank = sum(1 for l in lines if not l.strip()); code = len(lines) - blank
    return (len(raw), len(lines), code, com, blank)

def snapshot(sha):
    files, need = {}, []
    for l in sh("git", "ls-tree", "-r", "-l", sha).splitlines():
        meta, path = l.split("\t", 1)
        mode, typ, blob, size = meta.split()
        if typ != "blob" or path.endswith((".png", ".jpg", ".lock", ".gz", ".zip", ".xlsx")): continue
        size = int(size) if size.isdigit() else 0
        if path.endswith(SRC_EXT) or path.endswith((".md", ".rst", ".yaml", ".yml", ".json", ".sql", ".tf", ".bicep")) and size < 400_000:
            if blob not in _cache: need.append((blob, path))
            files[path] = ("blob", blob, size)
        else:
            files[path] = ("size", None, size)   # 巨大データ等は中身を読まない
    if need:
        proc = subprocess.Popen(["git", "cat-file", "--batch"], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        paths = dict(need)
        proc.stdin.write(("\n".join(b for b, _ in need) + "\n").encode()); proc.stdin.close()
        for b, _ in need:
            hdr = proc.stdout.readline().split(); n = int(hdr[2])
            raw = proc.stdout.read(n); proc.stdout.read(1)
            _cache[b] = _count(raw, paths[b])
        proc.wait()
    out = {}
    for path, (k, blob, size) in files.items():
        out[path] = _cache[blob] if k == "blob" else (size, 0, 0, 0, 0)
    return out

# 週次サンプル: 各週の最終 first-parent コミット + HEAD
log = [l.split() for l in sh("git", "log", "--first-parent", "--format=%H %cs").splitlines()]
byweek = {}
for sha, day in log:
    y, w, _ = date.fromisoformat(day).isocalendar()
    byweek.setdefault((y, w), (sha, day))
weeks = sorted(byweek)[-WEEKS:]
samples = [(byweek[k][1], snapshot(byweek[k][0])) for k in weeks]
latest_day, latest = samples[-1]

def agg(files, key):
    out = collections.defaultdict(lambda: [0, 0, 0, 0, 0, 0])  # bytes files lines code com blank
    for path, (b, ln, code, com, blank) in files.items():
        k = key(path)
        a = out[k]; a[0] += b; a[1] += 1; a[2] += ln; a[3] += code; a[4] += com; a[5] += blank
    return out

kinds = ["手順書", "hook", "ソース", "テスト", "判断記録", "research", "docs他", "データ", "設定・他"]
def series(key, idx=0):
    return {k: [agg(f, key).get(k, [0]*6)[idx] for _, f in samples] for k in set(key(p) for _, f in samples for p in f)}

def kb(n): return f"{n/1000:,.0f}"
def delta(a, b): return f"{(b-a)/a*100:+.0f}%" if a else "新規"

out = []
P = out.append
P(f"# 肥大レポート（試作） {latest_day} 時点")
P(f"\n週次の最終コミットで {len(samples)} 点（{samples[0][0]}〜{latest_day}）。単位は KB。閾値は仮。\n")

# ---- 種類別 ----
ks = series(lambda p: classify(p)[0])
P("## 1. 種類別の推移（KB）\n")
P("| 種類 | " + " | ".join(d[5:] for d, _ in samples) + " | 全期間 | 直近4週 |")
P("|---|" + "---:|" * (len(samples) + 2))
for k in kinds:
    v = ks.get(k, [0] * len(samples))
    p4 = v[-5] if len(v) >= 5 else v[0]
    P(f"| {k} | " + " | ".join(kb(x) for x in v) + f" | {delta(v[0], v[-1])} | {delta(p4, v[-1])} |")
ctx = [sum(ks.get(k, [0]*len(samples))[i] for k in CONTEXT) for i in range(len(samples))]
P("| **文脈に載る計** | " + " | ".join(f"**{kb(x)}**" for x in ctx) + f" | {delta(ctx[0], ctx[-1])} | {delta(ctx[-5] if len(ctx)>=5 else ctx[0], ctx[-1])} |")

# ---- ディレクトリ別 ----
ds = series(lambda p: classify(p)[1])
P("\n## 2. ディレクトリ別（現在の大きい順・KB）\n")
P("| ディレクトリ | 現在 | 直近4週 | 全期間 | 全体比 |")
P("|---|---:|---:|---:|---:|")
total = sum(v[-1] for v in ds.values())
for d, v in sorted(ds.items(), key=lambda x: -x[1][-1])[:10]:
    p4 = v[-5] if len(v) >= 5 else v[0]
    P(f"| `{d}` | {kb(v[-1])} | {delta(p4, v[-1])} | {delta(v[0], v[-1])} | {v[-1]*100//total}% |")

# ---- ソース: コード/コメント ----
P("\n## 3. ソース（.py / .sh）のコードとコメント（行数）\n")
src = lambda f: {p: s for p, s in f.items() if p.endswith((".py", ".sh", ".bash"))}
P("| 種類 | 時点 | コード行 | コメント行 | コメント率 |")
P("|---|---|---:|---:|---:|")
cr = {}
for k in ["ソース", "テスト", "hook"]:
    for idx in (0, len(samples) - 1):
        d, f = samples[idx]
        a = agg({p: s for p, s in src(f).items() if classify(p)[0] == k}, lambda p: k).get(k, [0]*6)
        rate = a[4] / max(a[3] + a[4], 1)
        if idx == len(samples) - 1: cr[k] = (rate, a[3], a[4])
        P(f"| {k} | {d[5:]} | {a[3]:,} | {a[4]:,} | {rate*100:.0f}% |")
src_lines = cr.get("ソース", (0, 0, 0))[1] + cr.get("hook", (0, 0, 0))[1]
test_lines = cr.get("テスト", (0, 0, 0))[1]
P(f"\nテスト / ソース（コード行）= **{test_lines/max(src_lines,1):.1f}** 倍")

# ---- 増えたファイル ----
P("\n## 4. 直近4週で増えたファイル Top 8（KB）\n")
base = samples[-5][1] if len(samples) >= 5 else samples[0][1]
grow = sorted(((latest[p][0] - base.get(p, (0,))[0], p) for p in latest), reverse=True)[:8]
P("| 増分 | 現在 | ファイル |")
P("|---:|---:|---|")
for g, p in grow: P(f"| {g/1000:+.1f} | {latest[p][0]/1000:.1f} | `{p}` |")

# ---- 手順書の追加/削除 ----
nums = sh("git", "log", "--since=28 days ago", "--numstat", "--format=",
          "--", "plugins/*/skills/*", "plugins/*/hooks/*")
add = dele = 0
for l in nums.splitlines():
    a = l.split("\t")
    if len(a) == 3 and a[0].isdigit(): add += int(a[0]); dele += int(a[1])
del_ratio = dele / max(add, 1)

# ---- research の孤立 ----
corpus = ""
for p in latest:
    if classify(p)[0] in ("手順書", "判断記録", "docs他"):
        corpus += (ROOT / p).read_text(errors="replace") if (ROOT / p).exists() else ""
res = [p for p in latest if classify(p)[0] == "research"]
orphans = [p for p in res if Path(p).name not in corpus and not p.endswith("instructions-audit-2026-12.md") or (Path(p).name not in corpus)]
orphans = sorted(set(orphans))
orphan_bytes = sum(latest[p][0] for p in orphans)

# ---- 所見 ----
findings = []
def F(sev, title, ev, act): findings.append((sev, title, ev, act))

ctx_now = ctx[-1]
if ctx_now > T["context_budget"]:
    F(1, "文脈に載る量が予算超過", f"手順書+hook = {kb(ctx_now)}KB（予算 {kb(T['context_budget'])}KB、超過 {kb(ctx_now - T['context_budget'])}KB）", "最大ファイルの分割・正本のスクリプト側への寄せ・hook 差し込み文の圧縮")
big = sorted(((latest[p][0], p) for p in latest if classify(p)[0] in CONTEXT), reverse=True)
for b, p in big[:3]:
    if b > T["single_file_max"] or b / ctx_now > T["single_file_share"]:
        F(1, "文脈に載る 1 ファイルが大きすぎる", f"`{p}` = {kb(b)}KB（文脈量の {b*100//ctx_now}%）", "役割ごとに分割し、必要な節だけ読む形にする")
for k in kinds:
    v = ks.get(k, [0] * len(samples)); p4 = v[-5] if len(v) >= 5 else v[0]
    if p4 and (v[-1] - p4) / p4 > T["growth_4w"] and v[-1] > 20_000:
        F(2 if k not in CONTEXT else 1, f"{k}が直近4週で急成長", f"{kb(p4)}KB → {kb(v[-1])}KB（{delta(p4, v[-1])}）", "増えた上位ファイル（節4）を確認し、足した理由と外す契機を決める")
if add and del_ratio < T["delete_ratio"]:
    F(2, "文脈に載るものへ足すだけで消していない", f"直近4週で追加 {add} 行 / 削除 {dele} 行（削除率 {del_ratio*100:.0f}%、下限 {T['delete_ratio']*100:.0f}%）", "足す変更に削除か分割を伴わせる（C1）")
for k, (rate, c, cm) in cr.items():
    if rate > T["comment_ratio"] and cm > 200:
        F(3, f"{k}のコメント率が高い", f"コメント {cm:,} 行 / コード {c:,} 行（{rate*100:.0f}%）", "コメントに経緯が溜まっていないか確認。経緯は判断記録・issue へ")
tr = test_lines / max(src_lines, 1)
if tr > T["test_to_src"]:
    F(2, "テストがソースに比べて大きい", f"テスト {test_lines:,} 行 / ソース {src_lines:,} 行 = {tr:.1f} 倍（上限 {T['test_to_src']} 倍）", "テストが手順書の複雑さを固定していないか。重複テストの整理")
if res and len(orphans) / len(res) > T["orphan_research"]:
    F(3, "research の多くがどこからも参照されていない", f"{len(res)} 本中 {len(orphans)} 本が被参照0（{kb(orphan_bytes)}KB）", "判断・手順へ反映済みなら要約だけ残して畳む、または archive へ")

P("\n## 5. 所見（定型）\n")
if not findings: P("閾値を超えた項目はありません。")
for i, (sev, t, ev, act) in enumerate(sorted(findings, key=lambda x: x[0]), 1):
    mark = {1: "🔴", 2: "🟠", 3: "🟡"}[sev]
    P(f"{i}. {mark} **{t}**\n   - 根拠: {ev}\n   - 次の一手: {act}")
if orphans:
    P("\n被参照0の research: " + "、".join(f"`{Path(p).name}`" for p in orphans))

print("\n".join(out))
