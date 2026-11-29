#!/bin/bash
#
# 中継: 同じ名前の本体 hooks/impl/<この名前> を、今入っている版のものに差し替えて exec する。
#
# ⚠️ このファイルは変えない前提で書いている。hook のプロセスは起動時の版のまま動き続けるので、
# この中継は古い版に残ったまま、新しい版の本体を呼ぶ側に回る。変えても、すでに動いているセッションには
# 届かない。ロジックは hooks/impl/ の本体に書く（hooks.json はこの中継だけを指す）。
# 4 本（update-plugins / deny-mattpocock-implement / pr-review-dispatch / tdd-seam-policy）は同一内容で、
# 名前は自分のファイル名から取る。共通ファイルへの source はしない（古い版と食い違うため）。
#
# 新しい版の場所は installed_plugins.json の dev-workflow@hayato の installPath
# （引き方は templates/ready_wait_merge.sh と同じ: このプロジェクト向け → user スコープ → 先頭。jq 式は同じだが、
# `projectPath` と照合する値だけ違う: あちらは自分の置き場所から求めたリポのルート、こちらは
# ${CLAUDE_PROJECT_DIR:-$PWD}。hook の中継はリポの中に置かれないので、置き場所からは求められない）。
# 引けない・その版に本体が無い・jq が無いときは、この中継と同じ版の本体を呼ぶ（今より悪くしない）。
name="${0##*/}"
here="${0%/*}"
body="${here}/impl/${name}"

installed="${CLAUDE_CONFIG_DIR:-${HOME}/.claude}/plugins/installed_plugins.json"
if command -v jq >/dev/null 2>&1 && [ -f "$installed" ]; then
  root="$(jq -r --arg key "dev-workflow@hayato" --arg proj "${CLAUDE_PROJECT_DIR:-$PWD}" '
    (.plugins[$key] // [])
    | ( map(select(.projectPath == $proj)) + map(select(.scope == "user")) + . )
    | .[0].installPath // empty
  ' "$installed" 2>/dev/null)"
  if [ -n "$root" ] && [ -x "${root}/hooks/impl/${name}" ]; then
    body="${root}/hooks/impl/${name}"
  fi
fi
exec "$body" "$@"
