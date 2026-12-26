# claude-skills

複数プロジェクトで共有する Claude Code のスキルを配るプラグインマーケットプレイス。
ここを直せば、有効化している全プロジェクトに効く。

## 収録プラグイン

| プラグイン | 中身 |
|---|---|
| `dev-workflow` | プロジェクト非依存の開発ワークフロー。スキル 6 本（`issue-inventory` / `review-dialogue` / `create-ccw-session` / `ready-merge` / `session-closeout` / `retro-closeout`）と hook 9 本（`guard-ready-push` / `pr-review-dispatch` / `tdd-seam-policy` / `deny-mattpocock-implement` / `update-plugins` / `trim-list-sessions` / `trim-list-events` / `trim-list-triggers` / `record-dispatch`）、マージゲートのスクリプト（`ready_wait_merge.sh` / `judge_gate_checks.sh`） |

## 導入する

ユーザー設定（`~/.claude/settings.json`）に追記する（mattpocock/skills と並べて書ける）。

```jsonc
{
  "extraKnownMarketplaces": {
    "hayato": { "source": { "source": "github", "repo": "hayato1980/claude-skills" } }
  },
  "enabledPlugins": {
    "dev-workflow@hayato": true
  }
}
```

- **リポの `.claude/settings.json` に書くだけでは入らない**（追跡下の設定ではプラグインが有効化されない）。各自のユーザー設定に書くか、下記のクラウド環境の Setup script で入れる。
- クラウド（Claude Code on the web）は、環境の **Setup script** 欄に次を足す。

  ```bash
  claude plugin marketplace add hayato1980/claude-skills || true
  claude plugin install dev-workflow@hayato || true
  ```

  Setup script はスナップショットを作るときにしか走らないので、**このリポジトリへの変更はすぐには届かない**（Setup script・許可ホストの変更か、約7日の期限切れで作り直されたとき）。そこでプラグイン自身が SessionStart hook（`update-plugins`）で `marketplace update` → `plugin update` を走らせ、終わるのを最大 30 秒待つ（`DEV_WORKFLOW_PLUGIN_UPDATE_WAIT` で変える。ログは `/tmp/dev-workflow-plugin-update.log`）。待てたら、読み込み済みの版（`CLAUDE_PLUGIN_ROOT`）と更新後の `installPath` を比べ、`installPath` の版が後に取り込まれたものなら、新しい版のスキルを読むよう文脈で知らせる（前後が分からなければ、違うことだけを知らせる。compact のときも、更新せずに比べて知らせ直す）。待ちきれなければ更新は背景で続き、次の claude プロセスから効く（このセッションには、次の `dev-workflow:*` の発動で知らせる）。セッションの途中で main が進む分は、`dev-workflow:*` のスキルの発動で拾う（`Skill` に登録済みの hook が呼ぶ）: 同じように版を比べて知らせ、更新を背景で走らせる（待たないので、その結果を知らせるのは次の発動）。同じ版の知らせはセッションにつき 1 回で、さらに新しい版が入れば、前の版は無効と言って知らせ直す（→ [判断 0020](./docs/decisions/0020-plugin-update-hook-waits-and-reports-stale-version.md)）。更新するのは `startup` と `dev-workflow:*` の発動のときで、`marketplace add` / `install` はしない（初回の導入は上の Setup script）。更新を止めるには環境変数 `DEV_WORKFLOW_SKIP_PLUGIN_UPDATE=1`（版の食い違いの通知も止まる。dispatch の規則は止まらない）。
- **hook は中継で最新の版の本体を呼ぶ。** hook のプロセスは起動時の版のまま動くので、`hooks.json` が指す `hooks/<名前>.sh` は薄い中継にして、`installed_plugins.json` の `dev-workflow@hayato` の `installPath` にある `hooks/impl/<名前>.sh`（本体）を `exec` する。新しい版の場所が引けない・その版に本体が無い・`jq` が無いときは、同じ版の本体を呼ぶ。中継は古い版に残り続けるので**変えない**（ロジックは `hooks/impl/` に書く）。本体は `CLAUDE_PLUGIN_ROOT` を使わず、自分の置き場所から周りのファイルを探す。
  - **中継で直らないもの:** `hooks.json` への新しい登録は、プロセスの起動時に決まるので、スナップショットが作り直されるまで効かない。新しい挙動は、既にある登録の本体を広げて足す。すべてのツール呼び出しで動く汎用の登録は採らない（呼び出しのたびにシェルを起動する）。例外は `Bash` の 2 つだけ。PostToolUse（`pr-review-dispatch`）: GitHub MCP が使えない環境では PR を `gh api` で作るので、Bash を見ないとレビュー dispatch が抜ける。`pulls` を含まない入力は本体が `jq` を起動する前に捨てる。この登録が効くまでの穴は、`Skill` の登録の本体が保険で埋める。PreToolUse（`guard-ready-push`）: ready の PR への `git push` と、`gh api` の `-f` / `--raw-field` に `@<パス>` を渡す呼び出し（ファイルの中身ではなくパスの文字列が送られる）は、実行の前にしか止められない。`gh`・`api`・`@` の並びも `git`・`push` の並びも含まない入力は、本体が python を起動する前に通す。
- ローカルは `/plugin marketplace update hayato` で更新する。
- `plugin.json` に `version` をあえて書かない（書くと版を上げ忘れた変更が配られない。無ければコミット単位で更新される）。

## プロジェクト固有の情報の置き場

スキル本文にはプロジェクト固有の情報（リポジトリ名・パス・ホスト名・業務ドメインの語）を書かない。
**このリポジトリは公開**なので、秘密・内部ホスト名・**非公開リポジトリの名前**も書かない。ファイルだけでなく、コミットメッセージ・プルリクの本文・コメントも同じ。

固有の情報は各プロジェクトの `docs/agents/*.md` に置き、スキルは実行時にそれを読む
（mattpocock/skills と同じ規約）。

スキル 1 つにつき 1 ファイル。**見出しは共有スキルとの契約**で、スキルは実行時にその見出しを読む（見出しを変えると壊れる）。

| ファイル | 読むスキル | 契約する見出しと中身 |
|---|---|---|
| `docs/agents/issue-tracker.md` | `create-ccw-session`・`issue-inventory` | 任意（ファイルごと無くてよい）: 課題管理先（GitHub の owner/repo、使うツール）、tracker に書くコメントの署名・定型<br>無いとき: 課題管理先は、`create-ccw-session` が `ccw-dispatch.md` の `source_url`、`issue-inventory` が `git remote -v` から決める。署名・定型は実行環境の既定に従う |
| `docs/agents/triage-labels.md` | `issue-inventory` | triage ラベルの対応表。棚卸しで除外するラベル・子セッションへ dispatch できないラベル・評価の補正 |
| `docs/agents/review-dialogue.md` | `review-dialogue` | `## オーナーマージの基準表`（基準・当たる・当たらない）／`## CI が走る条件`／`## push 前に流すコマンド` |
| `docs/agents/pr-merge-gate.md` | `ready-merge`・`ready_wait_merge.sh` | `## CI で止めるジョブ`（`- \`ジョブ名\`` の箇条書き。**無い・空ならマージしない**）<br>任意: `## ready 前に実行するコマンド`（`- \`コマンド\`` の箇条書き。draft → ready 化の前に書いた順に実行し、失敗したら ready にしない。**見出しが無ければ何もしない・見出しがあって空ならエラー**）<br>任意: `## マージ後に main で流すコマンド`（同じ書き方。マージ成功の**後**に、マージでできた main のコミットを一時的に取り出して書いた順に実行する。赤でもマージの結果は変えず、落ちたコマンドとマージのコミット SHA を標準エラーに出す。`--no-merge` では流さない。見出しが無ければ何もしない） |
| `docs/agents/ccw-dispatch.md` | `create-ccw-session` | `## dispatch を止めるラベル`／`## タグの決め方`／`## モデル表に足す行`／`## source_url`<br>任意: `## effort 表に足す行`<br>任意: `## PR を開くフローに足す行`（`` - `<スキル名>` `` の箇条書き。リポ固有の PR を開くフロー。見出しが無ければ mattpocock の固定フローだけ）<br>モデル表・effort 表の行の書き方と優先順位は [`create-session-args.md` のリポ固有の行](plugins/dev-workflow/skills/create-ccw-session/create-session-args.md#リポ固有の行) |
| `docs/agents/dev-workflow.md` | `deny-mattpocock-implement` hook | `## /implement` の下に `止める: はい`（または `いいえ`）。無ければ止めない |
| `docs/agents/plugin-update.md` | `update-plugins` hook | `## 更新するプラグイン` の下に `- \`プラグイン名@マーケットプレイス名\`` の箇条書き。**`dev-workflow@hayato` 自身は常に更新し、書いた一覧はそこに足される**（他のプラグインを更新したいときだけ書く。無ければ自身だけ） |

**表の「任意」の 2 種類と、改名の移行期間、値の形（`plugins/dev-workflow/agent-headings.json` のキー）**: 見出しチェックは、表の見出しをすべて「あること」として求める。例外は次の 3 つで、混同しないこと。読み取りの規則（見出しの完全一致・フェンス内を読まない・重複見出しの連結・旧い名前・必須と任意）は `plugins/dev-workflow/scripts/agent_doc.py` が 1 か所で持ち、チェックも `agent_doc.sh`・hook も同じものを呼ぶ。

- `optional: true`（ファイル単位）: **ファイル自体が無くてよい**。ファイルがあるなら、その `headings` はすべて要る。
- `optional_headings`（見出し単位）: **ファイルはあるが、その見出しは無くてよい**。後から足した見出しで、まだ書いていない利用側リポの CI を落とさないため。無ければスキルは何もしない（例: `pr-merge-gate.md` の `## ready 前に実行するコマンド`・`## マージ後に main で流すコマンド`）。
- `former_headings`（見出し → 旧い名前のリスト）: **改名した見出しの移行期間**。旧い名前のどれかがあれば、今の見出しがあるものとして通す。改名に追いついていない利用側リポの CI を落とさないため。スキルも旧い名前の節を読む（`check_heading_references.py` が、旧い名前もスキル本文と README の表にあることを求める）。利用側リポは今の見出しへ書き換えてよく、全リポが書き換えたらこのキーを外す。

値の形は見出しごとに spec が宣言する。既定は `` - `値` `` の箇条書き。`value_keys`（見出し → キー名）に載せた見出しは `キー: 値` の行を読む（例: `## /implement` の `止める: はい`）。

### 各リポの CI から呼ぶもの

| 何を | どう呼ぶか |
|---|---|
| `docs/agents/*.md` の見出しチェック・`ccw-dispatch.md` のモデル表と effort 表の行のチェック・draft で CI を回さない構成のチェック | 既存のジョブの 1 ステップとして `uses: hayato1980/claude-skills/.github/actions/check-agent-headings@main`（先に checkout しておく。ジョブを増やさないので分単位の切り上げが増えない）。使っていないスキルのファイルは `with: ignore: docs/agents/xxx.md` で外す。draft の検査（下の「CI のトリガー」）から外すワークフローは `with: draft-ci-ignore: .github/workflows/xxx.yml` |
| 赤い PR を draft に戻して表でコメント | ジョブごと `uses: hayato1980/claude-skills/.github/workflows/return-to-draft.yml@main`。`with:` に `job-name` / `job-result` / `checks`（`名前=結果` を 1 行 1 件）、`secrets:` に `draft_token`（PR を draft 化できる PAT / App のトークン）だけを名指しで渡す。呼び出し側のジョブに `permissions: pull-requests: write` が要る。トークン未登録なら戻す操作はせず、コメントで「戻せていない」と伝えてジョブを赤にする |

**`return-to-draft.yml` は `@main` で参照すること**（sha やタグで固定しない）。中で呼ぶ composite action も `@main` なので、workflow だけを古い ref に固定すると、main での action の入力・本文の変更で壊れる、または挙動が黙って変わる。

`ccw-dispatch.md` の `## モデル表に足す行`・`## effort 表に足す行` は行も読み、`dispatch-args` が使わない行と、行が 1 つも無い見出し（「なし」「無し」と書いたモデル表を除く）を違反にする。

**見出しと表の行の違反で落ちるのは、PR が触った文書だけ。** 検査は `@main` で呼ばれて厳しくなることがあるので、何も変えていないリポの無関係な PR は止めない。

- PR が触った `docs/agents/` の文書（消した・改名したものを含む）の違反は、`::error` で落とす。
- PR が触っていない文書の違反と、PR でない実行（main への push など）の違反は、直し方ごと `::warning` で出して通す。
- 触ったファイルは比較 API で読むので、浅い checkout のままでよい。`root` はリポの根でもその下でもよい。ワークフローのトークンに要る権限は `contents: read`（private リポの checkout に要るものと同じ）。
- 一覧を読めないとき（権限が無い、変更が 300 ファイル以上で打ち切られる、`root` が git の checkout の中に無いなど）は、違反をすべて落とし、読めなかったことを出力に書く。

見出しの照合は**行の完全一致**（行末の空白・CR は不一致）。スキル側が行の完全一致で読むのと同じ規則にしてある。

必須の見出しの一覧は [`plugins/dev-workflow/agent-headings.json`](./plugins/dev-workflow/agent-headings.json) の 1 か所だけ。スキルを足したり見出しを変えたりしたら一覧も直す（`scripts/ci/check_heading_references.py` が、CI のステップで一覧・この README の表・スキル本文の食い違いを落とす）。

### CI のトリガー（draft の PR では回さない）

共有スキル（`ready_wait_merge.sh`・`review-dialogue`）は、利用側の CI が次の形だと前提にしている（→ [0011](./docs/decisions/0011-consumer-ci-does-not-run-on-draft-prs.md)）。`check-agent-headings` が `.github/workflows/` の `pull_request` / `pull_request_target` で起動するワークフローを調べ、外れていれば落とす。

- `types` を明示し、`ready_for_review` を入れ、`synchronize` を入れない（例 `types: [opened, ready_for_review]`。省略すると既定で `synchronize` が入る）。
- 各ジョブの `if` で draft を除く。推奨形は `if: ${{ github.event_name != 'pull_request' || !github.event.pull_request.draft }}`（ほかの条件は `&&` でつなぐ）。検査は `if` を draft の PR の状況で評価し、偽と決まらなければ落とす（`github.ref` などほかの文脈だけに頼る式も落ちる。`draft != 'true'` は GitHub では draft を除けない）。除いたジョブに `needs` でぶら下がるジョブは、`always()` / `!cancelled()` を使わなければ要らない。
- 検査は `pull_request` 系のトリガーと `synchronize` しか見ない。ブランチ指定の無い `on: push` や、`labeled` などの `types` を足すと draft でも走るが、検査は通る。
- 赤くなった PR は `return-to-draft.yml` で draft に戻す（ready 後の push では回し直されないので、draft → ready で回し直す）。

### 各リポに置く中継スクリプト

`scripts/ci/ready_wait_merge.sh` を、プラグインの [`templates/ready_wait_merge.sh`](./plugins/dev-workflow/templates/ready_wait_merge.sh) のままコピーして置く（実行権限つき）。
プラグイン本体の場所を、先頭に `--plugin-root <dir>` があればその版、無ければ `~/.claude/plugins/installed_plugins.json` から探して呼ぶだけで、ロジックは持たない（`--plugin-root` を受けるのは `session_closeout` の中継と同じ。古い写しは `--plugin-root` を本体へそのまま渡し、本体が `result: stale-relay`（終了コード 1）で止めるので、テンプレートが変わったら写しを取り込み直す）。
許可ルール `Bash(scripts/ci/ready_wait_merge.sh*)` が固定のパスを指す必要があるため、中継を残している。
`session-closeout` も同じ形で、[`templates/session_closeout.sh`](./plugins/dev-workflow/templates/session_closeout.sh) を `scripts/ci/session_closeout.sh` に置き、許可ルール `Bash(scripts/ci/session_closeout.sh*)` を足す。対象リポは `git remote origin` から読む（設定ファイルは要らない）。

中継（`ready_wait_merge` / `session_closeout` とも）は、先頭に `--plugin-root <dir>` があればその版の `scripts/<名前>.sh` を呼び、無ければ `~/.claude/plugins/installed_plugins.json` の `installPath` を使う。スキルは自分の base directory から根（`<base>/../..`）を組み立てて渡すので、スキル本文と本体の版が食い違わない。`<dir>` は `${CLAUDE_CONFIG_DIR:-~/.claude}/plugins/cache/<マーケット>/dev-workflow/<版>` の下でなければ、終了コード 1 で止める。**テンプレートを更新したら、各リポの写しにも取り込む**（中継自身は版を選べないので、写しが古いと `--plugin-root` を知らない）。

このリポ（claude-skills）では、`templates/*.sh`・`scripts/ci/*.sh` と hook の中継（`hooks/*.sh`）は手で直さない。`scripts/relays/` の入力から `python scripts/relays/gen.py` で生成し、`gen.py --check` を CI で回している。直すのは入力の側。

写しの取り込み方（各リポで 1 回。テンプレートが変わったらやり直す）:

```bash
base=https://raw.githubusercontent.com/hayato1980/claude-skills/main/plugins/dev-workflow/templates
curl -fsSL "$base/ready_wait_merge.sh" -o scripts/ci/ready_wait_merge.sh
curl -fsSL "$base/session_closeout.sh" -o scripts/ci/session_closeout.sh
chmod +x scripts/ci/ready_wait_merge.sh scripts/ci/session_closeout.sh
```

**2 本とも取り込み直す**（片方だけだと食い違う）。写しが古いかは共有 CI 検査（`check-agent-headings` の `check_relays.py`）がテンプレートと比べて分かる（写しが無いことは問題にしない）。

- 動きに関わる行が違う写し・実行権限が無い写しは、`::error` で落とす。
- 差がコメント行（行頭の空白を除いて `#` で始まる行。1 行目の shebang は除く）と空行だけなら、`::warning` を出して通す。
- 中身が違うときの警告・エラーには、diff と取得コマンドが載る。コマンドの URL は、CI が比べたのと同じ版のテンプレートを持つコミットを指す（コミットを引けなかったときは、アクションの ref を指してそう書く）。

意図して古い版を置くリポは入力 `relay-ignore`（`scripts/ci/xxx.sh` を空白区切り）で外す。古い写しは `--plugin-root` を本体へそのまま渡し、本体が `result: stale-relay`（終了コード 1）で止める。このリポの写しがテンプレートと一致することは `tests/test_relay_gen.py` と `check_all.sh` の `relays` が確かめる。
**`review-dialogue` を使うリポにも `session_closeout` の中継と許可ルールが要る**（往復の「相手を引く」を `counterpart` サブコマンドが、dispatch する前の門を `gate` サブコマンドが判定し、`create_session` の引数を `dispatch-args` サブコマンドが組み立てるため。`session-closeout` を使わないリポでも同じ）。中継が無いと、スキルは「相手を引けなかった」と明示して人へ渡す。
`session_closeout` は締めの判定に限らず、セッションの関係を読む入口で、先頭の語で選ぶ（`counterpart` = 往復の相手、`events` = `list_events` の保存ファイルの読み出し、`gate` = dispatch する前の門で、通れば終了コード 0、止まれば 4、`dispatch-args` = `create_session` の引数の組み立て、`self-archive` = retro-closeout が自分をアーカイブしてよいかの判定、無ければ締めの判定）。
許可ルールは `bash` を前置しない形で書く（auto mode では `bash …*` の許可ルールが無効になる）。

**許可ルールの置き場は、セッションの動く場所で決まる。** 効いていないと、中継の呼び出しは auto mode の分類器の判定に回り、マージの手順が拒否されることがある。

- **クラウド（Claude Code on the web）: ユーザー設定（`~/.claude/settings.json`）。** クラウドのセッションでは、リポの `.claude/settings.json` に置いた `permissions.allow` は効かなかった（リポの許可ルールは[信頼したフォルダでだけ有効](https://code.claude.com/docs/en/permissions#project-allow-rules-and-workspace-trust)で、信頼した扱いになっていないためとみられる）。環境の Setup script 欄に、下の処理を足す。
- **手元: リポの `.claude/settings.json`。** フォルダを信頼すると効く。

クラウドの Setup script に足す処理（既存の設定は残り、何度流してもルールは重複しない。効くのは、足したあとに始めたセッションから）:

```bash
python3 - <<'PY' || true
import json, os
rules = [
    "Bash(scripts/ci/ready_wait_merge.sh*)",
]
p = os.path.expanduser("~/.claude/settings.json")
os.makedirs(os.path.dirname(p), exist_ok=True)
d = json.load(open(p)) if os.path.exists(p) else {}
allow = d.setdefault("permissions", {}).setdefault("allow", [])
missing = [r for r in rules if r not in allow]
if missing:
    allow.extend(missing)
    text = json.dumps(d, indent=2) + "\n"
    open(p, "w").write(text)
PY
```

例が足すのは `ready_wait_merge.sh` のルールだけ。`Bash(scripts/ci/session_closeout.sh*)` と、下の `create_session` のルールも、クラウドで効かせるには `rules` に足す（リポの設定に置いただけでは、分類器の判定に回る）。

⚠️ **`ready_wait_merge.sh` の許可ルールが効くと、`needs-owner-merge` に当たらない PR は、人が見ないままマージされる。** 人が見てからマージしたい変更は、`docs/agents/review-dialogue.md` の `## オーナーマージの基準表` に書く。分類器の拒否を安全装置として当てにしない（同じ呼び出しでも、通るときと拒否されるときがある）。

**自動レビュー dispatch を使うリポ（`claude/issue-<番号>` の PR 作成後に子が `create_session` でレビュー側を dispatch する）は、許可ルール `mcp__claude-code-remote__create_session` も足す。** 置き場は上と同じ。効いていないと auto モードの分類器が `create_session` を拒否することがあり（`automode-blocked`）、そのときはオーナーが許可するまでレビューが始まらない。許可は `create_session` 全体に効き、レビュー dispatch だけには絞れない。拒否されたときの子の動き（迂回せず止まり、オーナーに伝えて待つ）は [`child-review-dispatch.md`](./plugins/dev-workflow/skills/review-dialogue/child-review-dispatch.md)。

`create_session` 以外の往復のツール（`create_trigger` / `delete_trigger` / `send_later`）も、auto モードの分類器に拒否されうる。これらには許可ルールを置かない（許可は引数で絞れず、範囲が往復を大きく超えるため）。拒否されたら、`create_session` と同じく迂回せず止まり、オーナーに伝えて待つ。

無ければ、スキルは `git remote -v` などから推測するか、ユーザーに聞いて止まる。

## 親が作業を dispatch に回す（SessionStart の差し込み）

`docs/agents/ccw-dispatch.md` があるリポでは、`update-plugins` hook が SessionStart（compact を含む）で、作業の依頼を子セッションへ dispatch する規則を短い文で差し込む。本文は `create-ccw-session` の「親の入口」（[判断 0022](./docs/decisions/0022-parent-routes-work-requests-to-dispatch.md)）。

- **有効になる条件:** `docs/agents/ccw-dispatch.md` がある。各リポで足す設定は無い（プラグインを更新すれば届く）。
- **dispatch する:** ファイル（コード・文書・設定）を変える依頼。
- **親が直接やる:** 質問・調査・読み取り、issue・ラベル・コメントの操作、オーナーが「ここでやって」と明示した作業。
- **例外:** 最初の依頼が「issue #N / PR #N に取り組む。Skill ツールで〜を発動する」で始まるセッションは dispatch された子で、この規則に従わない。

## 判断の記録

手順として今も効いている判断は [`docs/decisions/`](./docs/decisions/)。

調査の結果（手順や判断を変える前に数字で確かめたこと。集計に使ったコマンドつき）は [`docs/research/`](./docs/research/)。

## 観察の記録

`dev-workflow` を使うリポでは、修正側のセッションが、作業の PR に `docs/observations/issue-<番号>.md`（issue を持たない PR は `pr-<PR 番号>.md`）を足すことがある。「1 回では弱いが、繰り返すなら実害」という気づきの記録で、`issue-inventory` の棚卸しが数えて、格上げ（起票）か削除をする。設定は要らない（→ [判断 0025](./docs/decisions/0025-observations-are-files-in-the-repo-being-worked-on.md)）。

## 検証

```bash
claude plugin validate .
python -m pytest tests -q   # jq が必要
```
