# CLAUDE.md — kinletter（手書き手紙マシン）

Writing Robot T-A4（GRBL）に便箋を縦書きで手書きさせるツール。まず README.md、クラウドの形は DEPLOY.md。

- 操作画面（`kinletter/web/`）は Railway で動き、main に push すると自動でデプロイされる
- ロボットPCは `START.bat` を押したときに `git pull` で最新を取り込み、`START.bat worker` で書く

## 絶対に守ること

1. **ロボットが動く操作の前は、必ず止まって人に確認する。**
   `python -m kinletter worker`（`--fake` 以外）・`frame`（`--fake` 以外）・`GrblMachine.run` を呼ぶコード全部。
   紙とペンのセット、原点合わせ（電源OFF→ヘッドを紙の左下へ→電源ON）は人の作業なので、終わったか必ず聞く。
2. **secrets/ と鍵を扱わない。** 中身を読み上げない・コミットしない。合言葉や API キーをコードに書かない
   （クラウドは Railway の Variables、ロボットPCは secrets/）。`git add -A` / `git add .` は使わず、ファイル名を指定して add する。
3. **calibration.json と settings.local.toml はロボットPCのもの。** git に入れない・勝手に変えない。
4. 安全網（`machine.check_program` / `layout.safety_problems`）を外したり緩めたりしない。
5. **push の前に `python -m pytest` を通す。** main への push はそのまま本番（Railway）に出る。
   ロボットPCとクラウドの間の API（`/api/robot/*` と `jobs/http.py`）を変えるときは、両方を同時に直す
   （ロボットPCは古い版のまま動いていることがある）。

## 開発のしかた

- テスト：`python -m pytest`（ロボット不要。偽の機械 FakeMachine・偽のシリアル FakeSerial を使う）
- 画面をローカルで試す：
  `KINLETTER_PASSWORD=pw KINLETTER_ROBOT_TOKEN=tok python -m kinletter.web` → http://localhost:8000
  （Windows は `set KINLETTER_PASSWORD=pw` などで先に設定）
- 画面の見た目は `kinletter/web/static/`（index.html・style.css・app.js）。ビルド不要、ただのファイル
- 線を作る処理（letter → wrap → typeset → layout → gcode）は純粋な関数に保つ。シリアルやファイルに触るのは
  machine/・jobs/・web/・cli.py だけ
- 設定は Settings を引数で渡す。モジュールの変数を外から書き換えない（変えるなら dataclasses.replace）
- 書字エンジンの見た目を変えたら、プレビューの SVG を目で確かめてから実機へ
