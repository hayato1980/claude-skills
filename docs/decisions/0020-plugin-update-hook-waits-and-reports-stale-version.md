# 0020: 更新 hook は更新を待ち、読み込んだ版が古ければ新しい版の置き場所を文脈で渡す

## 背景

クラウド環境の Setup script の結果はキャッシュされる。そのため、セッションは古い版の dev-workflow で起動しうる。SessionStart hook（`update-plugins`）は背景で更新するが、そのプロセスのスキルの base directory は古い版のまま。スクリプトの中継も `--plugin-root`（[0010](./0010-dispatch-gate-lives-in-one-script.md)「手放したもの」）で古い版の本体を呼ぶ。その結果、マージ済みの修正が親にも、dispatch した子にも届かない。

決定の根拠になる 2 点がある。

- hook が更新を待つと、`claude -p` では base directory が新しい版になる（プロセスは hook の終わりを待ってから版を決める）。背景に出したままだと、プロセスの終わりまで古い版のまま。
- CCW のプロセスは先に起動して待機している（`--preload`）ので、hook より前に版を決める。待つだけでは届かないので、知らせる手段が要る。

## 決めたこと

- **hook は更新を最大 `DEV_WORKFLOW_PLUGIN_UPDATE_WAIT` 秒（既定 30）待つ。** 更新そのものは今までどおり `setsid` で切り離し、待ちきれなければ背景で続ける。
- **待てたら、読み込んだ版（`CLAUDE_PLUGIN_ROOT`）と `installed_plugins.json` の `installPath` を比べる。** 違えば SessionStart の `additionalContext` で新しい版の置き場所を渡す。文言は条件付きにする。「Skill ツールが示す base directory が新しい版でなければ、`<installPath>/skills/<名前>/` を base directory として読み直す」。
- **compact のときも比べて知らせ直す**（matcher `compact`、更新はしない）。起動時の通知は compact で文脈から消えうるため。
- **同じコンテナの並行セッションは、ロックを握った側の更新が終わるのを待ってから比べる。** ロックを取れなかった側が「終わった」と取り違えて古い `installPath` と比べ、何も知らせないことを避ける。
- `--plugin-root` は base directory から決める取り決め（0010）のまま。base directory ごと新しい版に揃えるので、本文と本体の食い違いは起きない。

## 採らなかったもの

- **中継が `--plugin-root` を `installPath` から引く:** 0010 を戻すことになる。本文は古く本体は新しい、という食い違いが再発する。
- **README に限界を書くだけ:** 古い版はスナップショットが作り直されるまで（約 7 日）残る。

## 限界

- 効くのは、この修正を含む版がスナップショットに入ってから。それより古い版で起動したセッションは、古い hook の本体を呼ぶ（中継は `installPath` の本体を呼ぶが、hook の時点ではまだ古い版が入っている）。
- `hooks.json` に足した matcher `compact` は、プロセスの起動時に決まるので、この修正を含む版がスナップショットに入るまで効かない（上と同じ）。
- 実際の CCW の待機プロセスで通知が届き、新しい版が読まれるかは、スナップショットに入ってから確かめる。
- 起動が最大 30 秒遅くなりうる。
