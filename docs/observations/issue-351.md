## new-output-word-collides-with-glossary

- 日付: 2026-12-19
- セッション: session_015GbAvRDkP66ipm3RqnBGu5
- PR: #347
- 何が起きたか: 修正側が、出力に新しい種類の行 `do <文>` を足すとき、GLOSSARY に既にある「do 行」との衝突を確かめずに同じ語を使った。レビュー R1 で指摘され、GLOSSARY に用語を足して区別し、条件を含む行の語を変えた。
