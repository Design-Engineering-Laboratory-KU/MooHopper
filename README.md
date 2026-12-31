# MooHopper

Grasshopper (Rhino 8) 向けの多目的最適化プラグイン。

最適化の本体は Grasshopper から独立したコアとして実装し、Grasshopper・CLI・(将来的に) 専用 GUI のどこからでも同じ機能を使えるようにします。

## 構成 (予定)

```
            ┌──────────────┐
            │  core (Python)│  pymoo による多目的最適化 (NSGA-II / NSGA-III など)
            └──────┬───────┘
     ask / tell    │
   ┌───────────────┼────────────────┐
   │               │                │
Grasshopper      CLI           専用 GUI
プラグイン (C#)                   (将来)
```

| ディレクトリ | 内容 |
| --- | --- |
| `core/` | Python 製の最適化コアと CLI |
| `grasshopper/` | C# 製の Grasshopper プラグイン。コアと別プロセスで通信する |
| `gui/` | 専用 GUI (将来) |

コアは「次に評価する設計変数を渡す (ask) → 評価結果を受け取る (tell)」という方式で動くため、目的関数の評価を Grasshopper 側でも、CLI から呼ぶ外部プログラム側でも行えます。

## 最適化エンジン

[pymoo](https://github.com/anyoptimization/pymoo) (Apache-2.0) を利用します。

## 状態

- `core/`: 雛形あり。CLI から最適化を実行できます ([core/README.md](core/README.md))
- `grasshopper/`, `gui/`: 未着手
