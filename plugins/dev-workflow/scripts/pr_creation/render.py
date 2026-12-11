"""レビュー払い出しの差し込み文。"""

from __future__ import annotations

_FALLBACK_RULES = (
    "runbook の「修正側の手順」（と「ラウンドの閉じ方」）を読む。"
    "最低限: スレッドへの返信の先頭に役割マーカー [修正] を付ける。修正側はスレッドを resolve しない。"
    "返信と push のあとは、ラウンドの閉じ方の 4 手（相手を引く → ポーク → 自己チェックイン → 購読）で閉じてからターンを終える。"
)


def render(issue: int, plugin_root: str, rules: str | None) -> str:
    """`rules` は runbook「hook が差し込む最低限」の節の本文。無ければ runbook を読む案内に替える。"""
    msg = f"あなたは claude/issue-{issue} の draft PR を作成した実装セッションである。subscribe してターンを終える前に、"
    msg += f"オーナーの指示を待たず、create-ccw-session スキル（dev-workflow）の {plugin_root}/skills/create-ccw-session/child-review-dispatch.md の「PR 作成後の自動レビュー払い出し」を"
    msg += f"今すぐ実行せよ（対象 issue: #{issue}、ブランチ claude/issue-{issue}）。"
    msg += f"scripts/ci/session_closeout.sh --plugin-root {plugin_root} counterpart --want reviewer --issue {issue} を実行し、出力の call 行を全部呼んで、最後の rerun 行の引数を付けて同じコマンドを再実行する"
    msg += "（結果と --since・払い出した子はスクリプトが記録と自分の get_session から読む。判定が出るまで繰り返す。"
    msg += "呼び方と終了コードの扱いは review-dialogue の runbook「ラウンドの閉じ方」手順 1）。"
    msg += "found なら既に走っているので払い出さない。none なら create_session を 1 回呼ぶ。"
    msg += "ambiguous、または中継が無い・失敗・get_session の呼び出し失敗なら払い出さずに人へ渡す。判定を自分で書き直さない。"
    msg += "create_session が auto モードの分類器に拒否された（automode-blocked）ときは、迂回せず止まり、何をしたいかと要る許可（mcp__claude-code-remote__create_session の許可ルール）をオーナーに伝えて待つ。"
    msg += "伝え方と許可後の再実行は child-review-dispatch.md「PR 作成後の自動レビュー払い出し」が正本。"
    msg += "払い出したあと、最初のスレッド返信・push・ポークより前に、review-dialogue の runbook の「修正側の手順」と「ラウンドの閉じ方」を読む。"
    msg += f"読んでいなくても最低限守ること:\n{(rules or _FALLBACK_RULES).strip()}\n"
    msg += "自分で /code-review は回さない。"
    return msg
