# moohopper (core)

MooHopper の最適化コアと CLI。Grasshopper プラグイン・CLI・将来の GUI はすべてこのパッケージを通して最適化を行います。エンジンは [pymoo](https://github.com/anyoptimization/pymoo) (Apache-2.0) です。

コア自身は候補を評価しません。「評価してほしい候補を渡す (ask) → 結果を受け取る (tell)」を世代ごとに繰り返します。

## 開発環境

Python 3.11 以上が必要です。

```sh
cd core
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```

## 使い方

### `moohopper run` — 外部プログラムで評価して最適化

```sh
moohopper run examples/problem.json --evaluator "python examples/evaluate.py" -o result.json
```

世代ごとに評価プログラムを1回起動し、標準入力に候補を渡して、標準出力から結果を受け取ります。

```jsonc
// 標準入力
{"candidates": [{"id": 0, "variables": {"x": 1.2, "y": 0.4}}]}
// 標準出力
{"results": [{"id": 0, "objectives": {"f1": 6.4, "f2": 35.6}, "constraints": {"g1": -10.4, "g2": -50.1}}]}
```

`--algorithm` `--population-size` `--generations` `--seed` は問題ファイルの `settings` より優先されます。

### `moohopper serve` — フロントエンド用の ask/tell

標準入出力で、1行に1つの JSON をやり取りします。Grasshopper プラグインや GUI はこのプロセスを起動して通信します。

```jsonc
→ {"op": "start", "problem": {...}, "settings": {...}}
← {"ok": true, "settings": {...}}
→ {"op": "ask"}
← {"ok": true, "candidates": [{"id": 0, "variables": {...}}]}
→ {"op": "tell", "results": [{"id": 0, "objectives": {...}, "constraints": {...}}]}
← {"ok": true, "generation": 1, "evaluations": 40, "done": false}
→ {"op": "result"}
← {"ok": true, "pareto_front": [...], ...}
→ {"op": "stop"}
```

失敗した場合は `{"ok": false, "error": "..."}` が返り、セッションは続行できます。

### `moohopper algorithms` — 利用できるアルゴリズムの一覧

## 問題ファイル

[examples/problem.json](examples/problem.json) を参照してください。

- `variables`: 連続値の設計変数。`lower` < `upper`
- `objectives`: `direction` は `minimize` (既定) または `maximize`
- `constraints`: 不等式制約。値が 0 以下のとき満たされているとみなす
- `settings` (省略可): `algorithm` `population_size` `generations` `seed`

## 配布について

最終的にはインストーラー (Windows: exe, macOS: pkg) で、専用の Python 環境ごと配布します。そのため次の方針をとっています。

- 利用者の Python には依存しない。フロントエンドは同梱した Python で `moohopper serve` を起動する
- CLI は標準ライブラリのみで実装し、依存は pymoo とその依存パッケージに限る (同梱サイズを抑えるため)

インストーラーの作成自体は未着手です。
