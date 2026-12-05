# kinletter — 手書き手紙マシン

Writing Robot T-A4（GRBL 1.1h）で、便箋に縦書きの手紙を手書きさせる仕組み。
ポニー（automation-mail-maker）の書字ノウハウを引き継ぎ、構成をゼロから組み直したもの。
設計の全体像は設計書（Claude Docs「手紙マシン kinletter 設計書」）を参照。

## 全体の形

- **操作画面（クラウド・Railway）**：5人がブラウザやスマホから手紙を依頼・プレビュー・承認し、ロボットに合図を送る
- **ロボットPC**：`START.bat worker` で、クラウドの依頼を順番に取ってきて書く（外向きの通信だけ）
- **コードの修正**：GitHub のこのリポジトリをクラウド（Claude Code など）で直して push → Railway が自動で作り直し、
  ロボットPCは次の `START.bat` で最新を取り込む

クラウドの準備とロボットPCのつなぎ方は **DEPLOY.md**。

## はじめかた（Windows・ロボットPC）

1. Python 3.11 以上を入れる（インストール時に「Add Python to PATH」にチェック）
2. `START.bat` をダブルクリック → 仮想環境とライブラリを用意し、自己診断（check）を表示
3. ロボットなしで仕上がりを見る:

```bat
.venv\Scripts\python -m kinletter preview --company "株式会社テスト" --recipient "山田太郎" ^
  --body "先日はお時間をいただきありがとうございました。" -o preview.svg
```

`preview.svg` をブラウザで開くと、便箋の枠・罫線・ロボットが書く線そのものが見える。

## 毎日の流れ

```bat
python -m kinletter add --company "株式会社テスト" --recipient "山田太郎" --body-file body.txt
python -m kinletter list
python -m kinletter worker          ← 紙・ペン・原点を確認してから。y で開始
python -m kinletter next            ← 1枚書き終わって紙を替えたら（別の窓から）
python -m kinletter pause / resume / cancel
```

- 改行を自分で決めたいとき: `preview --print-layout` で出た文字列を直して `--layout-file` に渡す
  （1行＝1列、行頭の全角スペース＝字下げ、行頭の `＞`＝下揃え、空行＝1列あける）
- 主文を AI で作るとき: `add --ai "決裁前で止まっている。費用対効果を気にしている"`（要 API キー）
- ロボットなしで流れだけ: `worker --fake`

## ロボットの約束ごと（ポニーで確定）

- **原点**：電源ON時のヘッド位置が原点。書く前に「電源OFF → ヘッドを紙の左下へ → 電源ON」
- **ペンは Z 軸で向きが逆**（Z が大きいほど紙に着く）。値は calibration.json
- **USB は直挿し**（ハブを挟まない）。切れても区切りごとに再接続してやり直す

## ファイル

| 場所 | 中身 |
| --- | --- |
| `settings.toml` | みんな共通の設定（速さ・文字サイズの範囲・差出人） |
| `settings.local.toml` | このPCだけの設定（ロボットPCのクラウド接続先など）。git に入らない。見本は `settings.local.example.toml` |
| `calibration.json` | このPCで測った校正値（枠・ペン高さ・罫線・傾き）。git に入らない。無ければ `calibration.example.json` から作る |
| `Dockerfile` / `railway.json` | クラウド（Railway）で操作画面を動かす設定 |
| `secrets/` | API キー・サービスアカウント鍵。**git にも zip にも入れない** |
| `fonts/HitoriGothic.ttf` | 書字フォント（ひとりゴシック） |
| `kinletter/` | 本体（下表） |
| `tests/` | `python -m pytest` で全部ロボットなしで回る |

| モジュール | 役割 |
| --- | --- |
| `letter.py` | 拝啓〜敬具・日付・差出人・宛名の型に主文を差し込む |
| `ai.py` | 主文を Claude API で作る（任意） |
| `wrap.py` | 縦書きの折り返し（禁則・ちぎれ列の回避） |
| `glyphs.py` | フォントの字を1本線にする（skeletonize、字ごとにキャッシュ） |
| `typeset.py` | 1列を線にする（かな小さめ・お/ご接頭辞・句読点右上・回転） |
| `layout.py` | 罫線のマスに列を置き、枠に収まる最大の文字高さを決める。はみ出し・可動域を判定 |
| `gcode.py` | 線 → GRBL 命令（文字列を作るだけ） |
| `machine/` | GRBL との通信・偽の機械・一時停止/中止・安全網 |
| `jobs/` | 書き出し待ちキュー（SQLite / クラウドの操作画面 / スプレッドシート） |
| `web/` | 操作画面（Flask）。`static/` が画面の HTML・CSS・JS |
| `worker.py` | キューから1通ずつ取り出して書く常駐係 |
| `preview.py` | 配置結果を SVG に |
| `cli.py` | コマンド |
