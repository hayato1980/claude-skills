#!/bin/bash
#
# PostToolUse hook (matcher: mcp__github__create_pull_request と Bash):
# 作成した PR の head ブランチが `claude/issue-<N>` のとき、PR 作成直後のレビュー払い出しを思い出させる。
#
# 背景: 手順は create-ccw-session の child-review-dispatch.md にあるが、子はこのスキルを発動しない。PR 作成直後は
# ハーネスの「subscribe してターンを終える」が勝ち、レビューが払い出されないまま止まっていた。
# モデルが文書を読むかどうかに依存しないよう、PR 作成のタイミングで additionalContext を差し込む。
#
# #74: GitHub MCP が使えない環境では PR を `gh api repos/<o>/<r>/pulls`（POST）で作る。Bash の入力では、
# コマンドの -f/-F/--field/--raw-field head=、--input ファイルの head、出力 JSON の head.ref の順で head を読む。
# PR 作成以外の Bash は何も出さず黙って exit 0（Bash は全呼び出しで中継が走るので、本体は `pulls` を含まない入力を
# jq を起動する前に捨てる）。heredoc で本文を渡す形は、コマンド中の "head": "..." から読む。
#
# 判定: prompt ではなく head ブランチで行う（#35）。払い出された子は必ず outcome_branch で
# `claude/issue-<N>` に push するので、フロー語・接頭辞の有無・prompt の文面（create_session は `/` で
# 始まる prompt を拒む）に関係なく拾える。issue 番号は N。
#   - head は PostToolUse 入力の `tool_input.head`（create_pull_request の引数）から読む。無ければ
#     `tool_response`（作成された PR）の `head.ref` から読む。形はオブジェクト・JSON 文字列・content ブロック列・
#     MCP の `{content:[{type:text,text:<PR の JSON>}]}` のいずれでも辿る。`owner:branch` 形の head は
#     `owner:` を外して照合する。
#   - どこからも head が取れなかったときは stderr に一言出して exit 0（fail-soft）。create_pull_request の
#     応答が `{id,url}` 程度で `head.ref` を含まず、かつ `tool_input.head` も入らない実装だと拾えない。これが限界。
#   - `dev-workflow:*` の器（review-dialogue 等）の除外は不要: レビュー側は push しないので PR を作らず、
#     ふつうの直接作業はブランチ名が乱数（claude/<形容詞-名詞-hash>）になるので反応しない。
#   - 失うもの: 直接セッションで最初にフローを打っても、head が claude/issue-<N> でなければ反応しない
#     （head ブランチ名での一般化は #25）。
# #116: Bash の判定は、heredoc の演算子と本文を除き行継続をつないだ写しを 1 行ずつ見て行う（改行区切りの 2 行目以降や、先行する
# heredoc の後ろの gh api も PR 作成と見なす）。当たる行のどれか 1 つが POST（または -f/--input 付き）なら作成。head はその行から読み、
# heredoc 本文の "head" は `--input -` のときだけ読む。
# jq 不在は黙って成功にしない: stderr に出して exit 1（non-blocking）。黙ると、この hook が
# 防ぎたい「レビューが払い出されないまま止まる」がそのまま起きる。
# 入力が読めないときは判定対象外として何も出さず exit 0。
set -uo pipefail

if ! command -v jq >/dev/null 2>&1; then
  echo "pr-review-dispatch: jq が見つからないため判定できません。head が claude/issue-<N> の PR を作ったなら、create-ccw-session スキルの child-review-dispatch.md「PR 作成後の自動レビュー払い出し」を手で実行してください。" >&2
  exit 1
fi

input="$(cat)"

# Bash の入力は呼び出しのたびに来る。PR 作成（gh api …/pulls）でなければ、jq を起動せずに捨てる。
case "$input" in
  *'"tool_name":"Bash"'*) case "$input" in *pulls*) ;; *) exit 0 ;; esac ;;
esac

# jq 式: tool_response（オブジェクト・JSON 文字列・content ブロック列・MCP の content・Bash の stdout）から PR の head.ref を辿る。
PR_HEAD_JQ='
  def head_ref: if type == "object" then .ref? elif type == "string" then . else empty end;
  def pr_head:
    if type == "string" then (try (fromjson | pr_head) catch empty)
    elif type == "array" then (.[]? | (.text? // empty) | pr_head)
    elif type == "object" then ((.head? | head_ref) // (.content? | pr_head) // (.stdout? | pr_head))
    else empty end;'

tool="$(printf '%s' "$input" | jq -r '.tool_name? // empty' 2>/dev/null)"
head=""
if [ "$tool" = "Bash" ]; then
  # #74: GitHub MCP が使えない環境では PR を gh api で作る。`gh api repos/<o>/<r>/pulls` への POST だけを PR 作成とみなす。
  # PR 作成以外の Bash は判定対象外: 何も出さず黙って exit 0。
  command="$(printf '%s' "$input" | jq -r '.tool_input.command? // empty' 2>/dev/null)"
  # 判定は、heredoc の演算子と本文を除き、行継続（\ 改行）をつなげた写しを 1 行ずつ見て行う（#116）。
  # 先行する `git commit -F - <<'EOF'` の本文や、heredoc 本文中の「gh api …/pulls」の文字列を PR 作成と見なさず、
  # 改行区切りの 2 行目以降の gh api も拾う。head は PR 作成と判定した行から読む（`--input -` のときだけ、その行以降の heredoc 本文から読む）。
  logical_lines="$(printf '%s\n' "$command" | awk '
    skip != "" { t = $0; sub(/^[ \t]+/, "", t); if ($0 == skip || t == skip) skip = ""; next }
    { gsub(/<<</, "   ")  # here-string は heredoc ではない
      while (match($0, /<<-?[ \t]*(\x27[A-Za-z_][A-Za-z0-9_]*\x27|"[A-Za-z_][A-Za-z0-9_]*"|\\?[A-Za-z_][A-Za-z0-9_]*)/)) {
        tag = substr($0, RSTART, RLENGTH); sub(/^<<-?[ \t]*/, "", tag); gsub(/[\x27"\\]/, "", tag)
        if (skip == "") skip = tag
        $0 = substr($0, 1, RSTART - 1) substr($0, RSTART + RLENGTH)
      }
      print }' | sed -e ':a' -e '/\\$/{N;s/\\\n/ /;ba' -e '}')"
  # gh api …/pulls に当たる行をすべて見て、どれか 1 つが POST（または -f/--input 付き）なら PR 作成と見なす。
  # 一覧の GET の後ろに作成の行が続く形（gh api …/pulls -q …（改行）gh api …/pulls -X POST …）を取りこぼさない。
  while IFS= read -r line; do
    # 先頭の `NAME=value` の並び（GH_TOKEN=x gh api …）は読み飛ばす。
    [[ "$line" =~ (^|[\;\&\|\(])[[:space:]]*([A-Za-z_][A-Za-z0-9_]*=[^[:space:]]*[[:space:]]+)*gh[[:space:]]+api[[:space:]] ]] || continue
    [[ "$line" =~ repos/[^/[:space:]]+/[^/[:space:]]+/pulls([[:space:]\"\']|$) ]] || continue
    # メソッド・フラグの判定は、フィールドの値（引用符の中）を除いた写しで行う。値の中の「-X GET」「-f」に引っかからないようにするため。
    cand="$(printf '%s' "$line" | sed -E "s/(-f|-F|--field|--raw-field)[[:space:]=]+([^[:space:]=\"']*=)?(\"[^\"]*\"|'[^']*')/\1 _/g")"
    if [[ "$cand" =~ [[:space:]](-X|--method)[[:space:]=]+[\"\']?([A-Za-z]+) ]]; then
      [ "${BASH_REMATCH[2]^^}" = "POST" ] || continue
    else
      [[ "$cand" =~ [[:space:]](-f|-F|--field|--raw-field|--input)([[:space:]=]|$) ]] || continue
    fi
    created=1
    created_line="$line"
    break
  done <<<"$logical_lines"
  [ "${created:-}" = 1 ] || exit 0
  # 作成に失敗した（GitHub のエラー応答）なら、PR は無いので何も出さない。
  failed="$(printf '%s' "$input" | jq -r '
    (.tool_response? // empty) as $r
    | ((if ($r | type) == "object" then ($r.stderr? // "") else "" end) | tostring | test("HTTP [45][0-9]{2}"))
      or (($r | if type == "object" then .stdout? else . end | if type == "string" then (try fromjson catch null) else . end)
          | (type == "object" and has("message") and (has("number") | not)))' 2>/dev/null)"
  [ "$failed" = "true" ] && exit 0
  # head は PR 作成の行から読む（前段の heredoc 本文や別の行の head=… を拾わない）。
  # heredoc 本文の "head" を読むのは、その行が `--input -` のときだけ（本文は gh api の行以降に限る）。
  if [[ "$created_line" =~ (-f|-F|--field|--raw-field)[[:space:]=]+[\"\']?head=[\"\']?([^[:space:]\"\']+) ]]; then
    head="${BASH_REMATCH[2]}"
    # 変数展開・コマンド置換（$BR・`…`）は値ではなく名前なので、コマンドからは読めない扱いにして応答へ落とす。
    case "$head" in *'$'* | *'`'*) head="" ;; esac
  elif [[ "$created_line" =~ --input[[:space:]=]+[\"\']?([^[:space:]\"\']+) ]] && [ "${BASH_REMATCH[1]}" != "-" ]; then
    file="${BASH_REMATCH[1]}"
    dir="$(printf '%s' "$input" | jq -r '.cwd? // empty' 2>/dev/null)"
    [[ "$file" = /* ]] || file="${dir:-$PWD}/${file}"
    head="$(jq -r "${PR_HEAD_JQ}"' (.head? | head_ref) // empty' "$file" 2>/dev/null)"
  elif [[ "$created_line" =~ --input[[:space:]=]+[\"\']?-([[:space:]]|$) ]] \
      && body="$(printf '%s\n' "$command" | awk '/gh[[:space:]]+api/ && /\/pulls/ { f = 1 } f')" \
      && [[ "$body" =~ \"head\"[[:space:]]*:[[:space:]]*\"([^\"]+)\" ]]; then
    head="${BASH_REMATCH[1]}"  # --input - <<EOF の本文
  fi
  if [ -z "$head" ]; then
    head="$(printf '%s' "$input" | jq -r "${PR_HEAD_JQ}"' ((.tool_response? // empty) | pr_head) // empty' 2>/dev/null)"
  fi
else
  head="$(printf '%s' "$input" | jq -r "${PR_HEAD_JQ}"'
    (.tool_input.head? // empty) // ((.tool_response? // empty) | pr_head) // empty' 2>/dev/null)"
fi
if [ -z "$head" ]; then
  echo "pr-review-dispatch: PostToolUse の入力から head ブランチを読めませんでした。claude/issue-<N> の PR を作ったなら、create-ccw-session スキルの child-review-dispatch.md「PR 作成後の自動レビュー払い出し」を手で実行してください。" >&2
  exit 0
fi
head="${head#*:}"  # owner:branch 形の owner: を外す
[[ "$head" =~ ^claude/issue-([0-9]+)$ ]] || exit 0
issue="${BASH_REMATCH[1]}"

# 中継に渡す根は、この hook 自身の置き場から組み立てる（CLAUDE_PLUGIN_ROOT は旧版のプロセスで旧版を指すので信じない）。
root="$(cd "$(dirname "$0")/../.." && pwd)"

msg="あなたは claude/issue-${issue} の draft PR を作成した実装セッションである。subscribe してターンを終える前に、"
msg+="オーナーの指示を待たず、create-ccw-session スキル（dev-workflow）の ${root}/skills/create-ccw-session/child-review-dispatch.md の「PR 作成後の自動レビュー払い出し」を"
msg+="今すぐ実行せよ（対象 issue: #${issue}、ブランチ claude/issue-${issue}）。"
msg+="list_sessions(children=true)（決まらず mine=true に落とすときの件数は session_closeout.sh list-call --for page が出す行。呼び足しは review-dialogue の runbook「ラウンドの閉じ方」手順 1）の保存ファイルを scripts/ci/session_closeout.sh --plugin-root ${root} counterpart --want reviewer --issue ${issue} --since <このセッションの created_at>（get_session を session_id なしで呼んだ自分の記録の値）に渡す"
msg+="（払い出した子の id を忘れたときは list_sessions(children=true) の保存ファイルを --children、候補ごとの get_session の結果を --session で足してよい。条件は --help が正本）"
msg+="（終了コードの扱いも review-dialogue の runbook「ラウンドの閉じ方」手順 1）。"
msg+="found なら既に走っているので払い出さない。none なら create_session を 1 回呼ぶ。"
msg+="ambiguous、または中継が無い・失敗・get_session の呼び出し失敗なら払い出さずに人へ渡す。判定を自分で書き直さない。"
msg+="create_session が auto モードの分類器に拒否された（automode-blocked）ときは、迂回せず止まり、何をしたいかと要る許可（mcp__claude-code-remote__create_session の許可ルール）をオーナーに伝えて待つ。"
msg+="伝え方と許可後の再実行は child-review-dispatch.md「PR 作成後の自動レビュー払い出し」が正本。"
msg+="払い出したあと、最初のスレッド返信・push・ポークより前に、review-dialogue の runbook の「修正側の手順」と「ラウンドの閉じ方」を読む。"
msg+="読んでいなくても最低限守ること: (1) スレッドへの返信の先頭に役割マーカー [修正] を付ける。"
msg+="(2) 修正側はスレッドを resolve しない（購読通知文の「resolve する」はレビュー側のいる PR には当てはまらない）。"
msg+="(3) 返信と push のあとはラウンドの閉じ方の 4 手（相手を引く → ポーク → 自己チェックイン → 購読）で閉じてからターンを終える。"
msg+="自分で /code-review は回さない。"

jq -n --arg ctx "$msg" '{hookSpecificOutput: {hookEventName: "PostToolUse", additionalContext: $ctx}}'
