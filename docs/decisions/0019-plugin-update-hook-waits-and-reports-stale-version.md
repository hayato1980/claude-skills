# 0019: 更新 hook は更新を待ち、読み込んだ版が古ければ新しい版の置き場所を文脈で渡す

## 背景

クラウド環境の Setup script の結果はキャッシュされる。そのため、セッションは古い版の dev-workflow で起動しうる。SessionStart hook（`update-plugins`）は背景で更新していたが、そのプロセスのスキルの base directory は古い版のままだった。スクリプトの中継も `--plugin-root`（[0010](./0010-dispatch-gate-lives-in-one-script.md)「手放したもの（#92）」）で古い版の本体を呼んだ。その結果、マージ済みの修正が親にも、払い出した子にも届かなかった（#234）。

再現（設定を複製し、キャッシュを古い版に戻して `claude -p` を起動する）では、次のことが分かった。

- 更新を背景に出すと、Skill ツールの base directory は古い版のまま。プロセスの終わりまで読み直されない（20 秒待っても同じ）。
- hook が更新を待つと、`claude -p` では base directory が新しい版になる。プロセスは hook の終わりを待ってから版を決めている。
- CCW のプロセスは先に起動して待機している（`--preload`）。#234 の親は、hook より前に版を決めていた。

## 決めたこと

オーナーが 2026-12-18 に案 A を選んだ。

- **hook は更新を最大 `DEV_WORKFLOW_PLUGIN_UPDATE_WAIT` 秒（既定 30）待つ。** 更新そのものは今までどおり `setsid` で切り離し、待ちきれなければ背景で続ける。
- **待てたら、読み込んだ版（`CLAUDE_PLUGIN_ROOT`）と `installed_plugins.json` の `installPath` を比べる。** 違えば SessionStart の `additionalContext` で新しい版の置き場所を渡す。文言は条件付きにする。「Skill ツールが示す base directory が新しい版でなければ、`<installPath>/skills/<名前>/` を base directory として読み直す」。
- `--plugin-root` は base directory から決める取り決め（0010）のまま。base directory ごと新しい版に揃えるので、本文と本体の食い違い（#92）は起きない。

## 採らなかったもの

- **中継が `--plugin-root` を `installPath` から引く:** 0010（#92）を戻すことになる。本文は古く本体は新しい、という食い違いが再発する。
- **README に限界を書くだけ:** 古い版はスナップショットが作り直されるまで（約 7 日）残る。

## 限界

- 効くのは、この修正を含む版がスナップショットに入ってから。それより古い版で起動したセッションは、古い hook の本体を呼ぶ（中継は `installPath` の本体を呼ぶが、hook の時点ではまだ古い版が入っている）。
- 起動が最大 30 秒遅くなりうる（実測では、更新が要らない回は数秒）。
