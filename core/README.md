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

評価できなかった候補は `{"id": 0, "failed": true}` と返します。その候補は「評価できたどの候補よりも悪い」ものとして扱われ、探索は続きます。`serve` の `tell` でも同じです。

`--history history.jsonl` を付けると、評価した全候補を評価のたびにファイルへ追記します (下の「履歴ファイル」を参照)。

`--algorithm` `--population-size` `--generations` `--seed` は問題ファイルの `settings` より優先されます。

### `moohopper serve` — フロントエンド用の ask/tell

標準入出力で、1行に1つの JSON をやり取りします。Grasshopper プラグインや GUI はこのプロセスを起動して通信します。

```jsonc
→ {"op": "start", "problem": {...}, "settings": {...}, "history_file": "history.jsonl"}  // history_file は省略可
← {"ok": true, "settings": {...}}
→ {"op": "ask"}
← {"ok": true, "candidates": [{"id": 0, "variables": {...}}]}
→ {"op": "tell", "results": [{"id": 0, "objectives": {...}, "constraints": {...}}]}
← {"ok": true, "generation": 1, "evaluations": 40, "failures": 0, "reused": 0, "done": false, "exhausted": false}
→ {"op": "result"}
← {"ok": true, "pareto_front": [...], ...}
→ {"op": "history"}
← {"ok": true, "evaluations": [...]}  // これまでに評価した全候補
→ {"op": "stop"}
```

失敗した場合は `{"ok": false, "error": "..."}` が返り、セッションは続行できます。

整数変数や刻み付きの変数だけの小さな問題では、ありうる組み合わせをすべて評価し終えた時点で、指定した世代数より早く終了します。このとき `exhausted` が `true` になります。

### `moohopper algorithms` — 利用できるアルゴリズムの一覧

### `moohopper doctor` — 環境の確認

使われている Python とライブラリのバージョンを表示し、最適化を1ステップ動かして確かめます。`--require-bundled` を付けると、インストーラが同梱した Python 環境でなければ失敗します (インストール後の確認用)。

## 同じ設計は一度しか評価しない

探索が過去に評価した設計をもう一度提案した場合、コアは以前の結果を使い、フロントエンドには評価を依頼しません。`evaluations` は実際に評価した数、`reused` は以前の結果で済ませた数です。

## 履歴ファイル

1行に1つの JSON が入ったテキストファイル (JSON Lines) です。開始時に上書きされ、評価結果を受け取るたびに追記されるので、途中で止まってもそこまでの結果が残ります。

```jsonc
{"type": "start", "problem": {...}, "settings": {...}}
{"type": "evaluation", "id": 0, "generation": 1, "variables": {"x": 1.2, "y": 0.4}, "failed": false, "objectives": {"f1": 6.4, "f2": 35.6}, "constraints": {"g1": -10.4, "g2": -50.1}, "feasible": true}
{"type": "evaluation", "id": 1, "generation": 1, "variables": {"x": 4.9, "y": 2.8}, "failed": true}
```

## 問題ファイル

[examples/problem.json](examples/problem.json) を参照してください。

- `variables`: 設計変数。`lower` < `upper`。`"type": "integer"` を付けると整数値だけをとる (既定は `"real"`、連続値)。`"step": 0.1` のように刻みを付けると、`lower` から刻みごとの値だけをとる (整数変数の刻みは既定で 1)
- `objectives`: `direction` は `minimize` (既定) または `maximize`
- `constraints`: 不等式制約。値が 0 以下のとき満たされているとみなす
- `settings` (省略可): `algorithm` `population_size` `generations` `seed`

## 配布について

最終的にはインストーラー (Windows: exe, macOS: pkg) で、専用の Python 環境ごと配布します。そのため次の方針をとっています。

- 利用者の Python には依存しない。フロントエンドは同梱した Python で `moohopper serve` を起動する
- CLI は標準ライブラリのみで実装し、依存は pymoo とその依存パッケージに限る (同梱サイズを抑えるため)

インストーラーの作成自体は未着手です。
