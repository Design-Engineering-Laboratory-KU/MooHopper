# MooHopper Grasshopper プラグイン

Rhino 8 (Windows / macOS) 向けの Grasshopper プラグインです。最適化そのものは [core](../core/README.md) が別プロセスで行い、このプラグインはスライダーを動かして再計算し、結果を core に伝えます。

| プロジェクト | 内容 |
| --- | --- |
| `src/MooHopper.Client` | core (`moohopper serve`) と通信するライブラリ。Rhino に依存しない |
| `src/MooHopper.Grasshopper` | プラグイン本体 (`MooHopper.gha`) |
| `tests/MooHopper.Client.Tests` | `MooHopper.Client` のテスト。実際の core を起動して確認する |

## ビルドとテスト

.NET SDK 8 と、core の仮想環境 (`core/.venv`、作り方は [core/README.md](../core/README.md)) が必要です。

```sh
cd grasshopper
dotnet build
dotnet test
```

`src/MooHopper.Grasshopper/bin/Debug/net7.0/` に `MooHopper.gha` ができます。

## Rhino で読み込む

1. Rhino 8 で `GrasshopperDeveloperSettings` コマンドを実行する
2. Library Folders に `src/MooHopper.Grasshopper/bin/Debug/net7.0` のフルパスを追加する
3. Rhino を再起動して Grasshopper を開く。「MooHopper」タブにコンポーネントが出ます

## コンポーネントの使い方

| 入力 | 内容 |
| --- | --- |
| Variables (V) | 動かす Number Slider を直接つなぐ。スライダーの最小値・最大値が探索範囲になる。スライダーがとれる値 (整数・偶数・奇数、実数なら小数点以下の桁数) だけを試す |
| Objectives (O) | 最小化したい値。最大化したい値は符号を反転してつなぐ |
| Constraints (C) | 省略可。0 以下のとき制約を満たすとみなす |
| Population (P) | 1世代あたりに評価する個体数 (既定 20) |
| Generations (G) | 世代数 (既定 10) |
| Run (R) | false から true に変えると開始。実行中に false に戻すと中止 |
| Seed (S) | 省略可。乱数シード (整数)。同じ定義で同じシードなら同じ結果になる |
| Algorithm (A) | `nsga2` (既定。目的関数が2〜3個のとき向き) または `nsga3` (3個以上のとき向き) |
| Select (i) | 省略可。出力の解の番号 (ブランチ番号)。その解の値をスライダーに設定し、モデルにその解を表示する |
| File (F) | 省略可。評価した全個体を記録するファイル。実行中も随時追記される。既存のファイルは上書き。相対パスは Grasshopper ファイルのあるフォルダが基準。形式は [core/README.md](../core/README.md) の「履歴ファイル」を参照 |

| 出力 | 内容 |
| --- | --- |
| Status (S) | 進行状況 |
| Variables (V) | パレート解のスライダー値。1解につき1ブランチ |
| Objectives (O) | パレート解の目的関数値。1解につき1ブランチ |

実行が終わると、スライダーは開始前の値に戻ります。Select をつないでいる場合は、続けてその番号の解がスライダーに設定されます。Select による設定は、結果と番号の組み合わせごとに1回だけ行うので、そのあとスライダーを手で動かしても引き戻されません。

一度評価した設計が後の世代でもう一度提案された場合は、以前の結果を使い、再計算しません。そのため Status の評価数は「個体数 × 世代数」より少なくなることがあります。

評価に失敗した個体 (Objectives や Constraints の値が null・NaN、または個数が開始時と違う) は「評価できたどの個体よりも悪い」ものとして扱い、探索を続けます。失敗数は Status に表示されます。

## Python 環境の探し方

プラグインは次の順で core 用の Python を探します。

1. 環境変数 `MOOHOPPER_PYTHON`
2. `.gha` と同じフォルダの `moohopper-python.txt` に書かれたパス。Debug ビルドが `core/.venv` を指すように自動で書き出します
3. `.gha` と同じフォルダの `python/` (インストーラーが同梱する予定の場所)

## 未対応のこと

- 目的関数ごとの最大化の指定 (最大化したい値は符号を反転してつなぐ)
- コンポーネントのアイコン
- 前回の履歴ファイルからの再開
