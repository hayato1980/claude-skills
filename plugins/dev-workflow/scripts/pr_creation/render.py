"""レビュー dispatch の差し込み文。"""

from __future__ import annotations

from .detect import WIP_MARK


def render(issue: int, plugin_root: str, rules: str | None, *, pr_created: bool = True, wip: bool = False) -> str:
    """`rules` は runbook「hook が差し込む最低限」の節の本文。無ければ runbook を読む案内に替える。
    `wip` は PR の題に作業中の印（`detect.WIP_MARK`）がある。作った PR は途中経過なので、「今すぐ」でなく「完了したと判断したら自分で」にする。"""
    if not pr_created:
        lead, verb = f"claude/issue-{issue} の PR（draft）を作ったら、subscribe してターンを終える前に、", "自分で"
    elif wip:
        lead = f"あなたは claude/issue-{issue} の draft PR を作成した実装セッションだが、題に作業中の印（題の先頭の `{WIP_MARK}`）があるので途中経過と見なす。subscribe してターンを終える前に、"
        verb = "完了したと判断したら自分で"
    else:
        lead, verb = f"あなたは claude/issue-{issue} の draft PR を作成した実装セッションである。subscribe してターンを終える前に、", "今すぐ"
    msg = lead
    msg += f"オーナーの指示を待たず、create-ccw-session スキル（dev-workflow）の {plugin_root}/skills/create-ccw-session/child-review-dispatch.md の「PR 作成後の自動レビュー dispatch」を"
    msg += f"{verb}実行せよ（対象 issue: #{issue}、ブランチ claude/issue-{issue}）。"
    if not pr_created:
        msg += f"作業が途中の draft として作るなら、題の先頭に `{WIP_MARK}` を付ける（付けると、作ったあとの差し込み文は「完了したと判断したら」実行する形になる）。"
    msg += f"scripts/ci/session_closeout.sh --plugin-root {plugin_root} counterpart --want reviewer --issue {issue} を実行し、出力の call 行を全部呼んで、最後の rerun 行の引数を付けて同じコマンドを再実行する"
    msg += "（結果と --since・dispatch した子はスクリプトが記録と自分の get_session から読む。判定が出るまで繰り返す。"
    msg += "次の動きは出力の「次:」行が言う。引数の渡し方は review-dialogue の runbook「ラウンドの閉じ方」手順 1）。"
    msg += "found なら既に走っているので dispatch しない。none なら create_session を 1 回呼ぶ。"
    msg += "ambiguous、または中継が無い・失敗・get_session の呼び出し失敗なら dispatch せずに人へ渡す。判定を自分で書き直さない。"
    msg += "create_session が auto モードの分類器に拒否された（automode-blocked）ときは、迂回せず止まり、何をしたいかと要る許可（mcp__claude-code-remote__create_session の許可ルール）をオーナーに伝えて待つ。"
    msg += "伝え方と許可後の再実行は child-review-dispatch.md「PR 作成後の自動レビュー dispatch」が正本。"
    msg += "dispatch したあと、最初のスレッド返信・push・ポークより前に、child-review-dispatch.md 手順 3 のコードブロックに従い、場面ごとに runbook_section.py で review-dialogue の runbook の節を引く（runbook は通して読まない）。"
    # 規則の本文（`/code-review` を回さない旨も含む）は runbook の節が正本。節を読めたときだけ差し込む。
    # 読めないときは、上の「手順 3 に従って節を引く」の案内だけが残る（規則の写しは持たない）。
    if rules:
        msg += f"読んでいなくても最低限守ること:\n{rules.strip()}"
    return msg
