# フロー案と並行 PR の重なり

読むのは [`create-ccw-session`](./SKILL.md) の親と、後続の dispatch 案を出す [`session-closeout`](../session-closeout/SKILL.md)。「フロー案の出し方」はフロー語が無いときだけ、「並行 PR との重なり」は承認表を出すたびに使う。

## フロー案の出し方

フロー語が無いときだけ。`ask-matt` は Skill ツールから呼べないが、ファイルとして読む（発動禁止の設定は書き換えない）。

1. `find "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/cache" -path "*/skills/*/ask-matt/SKILL.md" | sort -V | tail -1` を `Read` する。無ければ聞き返して止める。
2. issue の本文・ラベルと、`gh api repos/{owner}/{repo}/issues/<番号>/comments` を読む（grilling の結論がコメントにあることが多い）。
3. 候補に `ls .claude/skills/*/SKILL.md` のリポ固有スキルと、導入済みプラグインのスキルも入れる。
4. **変えるものでフローを決める**（→ [判断 0023](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0023-doc-changes-go-to-writing-for-agents-and-get-reviewed.md)）。表に当たる issue はその行のフローを第一案にする。

   | 変えるもの | フロー |
   |---|---|
   | コードと、実行できるテスト（手順書・README などの文書も一緒に変えてよい。ADR・GLOSSARY は除く） | `tdd` |
   | 手順書・ランブック・スキル・エージェント定義・`CLAUDE.md`／`AGENTS.md`・`docs/agents/`・README などの文書だけ | `writing-for-agents` |
   | 判断記録（ADR）・`GLOSSARY.md` だけ | `domain-modeling` |
   | `docs/research/` だけ | `research` |

   文書だけを変える issue は `tdd` に回さず、表の文書の行のフローにする。ADR・GLOSSARY と、コードまたは手順書の両方を変える issue は、オーナーに分割を提案する。
5. 表に当たらない issue は、`ask-matt` の分岐表から第一案を 1 つ選ぶ。
6. どの案にも次を当てる。
   - **範囲・方針が本文にもコメントにも無い issue は dispatch しない。** フロー列に「オーナーのセッションで `/grill-with-docs` → `/to-tickets`」と書く。`grilling` 等の問い続けるスキルも案にしない（子の会話にオーナーがいない）。
   - 1 つに絞れなければ、第一案を載せ、次点と理由を理由列に書く。

## 並行 PR との重なり

承認表の下に 1 行添える。開いている `claude/issue-*` の PR（`gh api "repos/{owner}/{repo}/pulls?state=open&per_page=100&page=N"` の `head.ref` で絞る）の変更ファイル（`pulls/<PR 番号>/files?per_page=100&page=N`）のうち、dispatch する issue の本文（追記を含む）に出てくるファイルパスと同じものを持つ PR を `#<PR 番号>（<ファイル>）` で挙げる。どちらの呼び出しも `--paginate` に頼らず、100 件に満たないページが返るまで `page=N` を回す（既定の 30 件では重なりを見落とす）。無ければ「並行 PR との重なり: なし」。本文にファイルパスが無い issue では何も挙がらない（それでよい）。重なりがあるときは、オーナーが次のどちらかを選ぶ。**止めない**（知らせるだけで、dispatch の門ではない）:
  - 先の PR のマージを待ってから dispatch する（その issue の行を「dispatch しない」に書き換える）。
  - 「main を取り込む前提」を[本文に追記](./SKILL.md#範囲方針は本文に追記する)して dispatch する（子は ready 化の前に先の PR を取り込む）。
