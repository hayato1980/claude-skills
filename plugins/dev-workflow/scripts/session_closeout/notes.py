"""このモジュール群がエージェントの文脈へ足す文（判断 0021 の「対象」）。

経緯の検査と予算の検査は、このファイルを差し込み文として数える。文脈に出る文はここに置く。
"""

TRIGGERS_NOTE = "各予約の prompt などを落とした。全文は get_trigger で trigger_id を指定して 1 件ずつ読める。"
CLOSING_KEYWORD_MISSING = "本文に #{issue} を閉じるキーワードが無い（head が {head}。閉じるなら `Closes #{issue}` を書く）"
