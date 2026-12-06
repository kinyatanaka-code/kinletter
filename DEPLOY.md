# クラウドで動かす手順（Railway ＋ GitHub）

```
あなた（クラウドで修正）──push──▶ GitHub ──自動デプロイ──▶ Railway（操作画面）◀── 5人のブラウザ・スマホ
                                    │                              ▲
                                    └─ START.bat で git pull ──▶ ロボットPC（worker）─┘ 仕事を取りに行くだけ
```

- 画面やコードを直す：GitHub のこのリポジトリを Claude Code（Web・スマホ）などで開いて直し、push する
- Railway は push を検知して、操作画面を自動で作り直す（1〜3分）
- ロボットPCは次に `START.bat` を押したときに最新を取り込む

## 1. Railway に操作画面を作る（最初の1回）

1. https://railway.com で「New Project」→「Deploy from GitHub repo」→ `kinletter` を選ぶ
   （リポジトリ直下の `Dockerfile` と `railway.json` で自動的に作られる）
2. サービスを開き「Settings」→「Volumes」→「Add Volume」、Mount path に `/data`
   （依頼の一覧を保存する場所。これが無いとデプロイのたびに一覧が消える）
3. 「Variables」に次を入れる

| 名前 | 中身 |
| --- | --- |
| `KINLETTER_PASSWORD` | 画面に入る合言葉（チームで共有） |
| `KINLETTER_ROBOT_TOKEN` | ロボットPC用の合言葉。長いランダム文字列（下のコマンドで作れる） |
| `KINLETTER_SECRET` | ログインを保つための秘密の文字列。長いランダム文字列 |
| `ANTHROPIC_API_KEY` | AI で主文を作るなら（任意） |
| `KINLETTER_REQUIRE_APPROVAL` | `true` にすると依頼はいったん「承認待ち」になる（任意） |

ランダム文字列の作り方（どのPCでも）: `python -c "import secrets; print(secrets.token_urlsafe(32))"`

4. 「Settings」→「Networking」→「Generate Domain」で URL を作る（例 `https://kinletter-production.up.railway.app`）
5. その URL を開き、合言葉で入れれば完成

## 2. ロボットPCをクラウドにつなぐ（最初の1回）

1. Git for Windows を入れる（https://git-scm.com/download/win）
2. リポジトリを取ってくる（初回は GitHub のログイン画面が出る）
   ```bat
   cd %USERPROFILE%\Desktop
   git clone https://github.com/kinyatanaka-code/kinletter.git kinletter-git
   ```
3. 今までの `kinletter` フォルダから、このPCだけのファイルをコピーする
   - `calibration.json`（測った校正値）
4. `settings.local.example.toml` を `settings.local.toml` という名前でコピーし、`server_url` を Railway の URL にする
5. `secrets\robot_token.txt` を作り、Railway の `KINLETTER_ROBOT_TOKEN` と同じ文字列を1行で書く
6. `START.bat` → 自己診断に「操作画面との接続 つながりました」と出ればOK

## 3. 毎日の使い方

**おすすめ：電源を入れたら自動で起動させる（最初に1回だけ）**
ロボットPCで `INSTALL_AUTOSTART.bat` をダブルクリックする。これで、PC にサインインするたびに worker が
最小化した黒い画面（kinletter worker）で起動し、**一時停止の状態で**待つ。書き始めは画面の「再開」。
- 画面の「ロボットPCを最新版に更新・再起動」で、ロボットPCに触らずに最新版を取り込んで起動し直せる
- worker が何かで止まっても、15秒後に自動で起動し直す
- やめるときは `UNINSTALL_AUTOSTART.bat`

自動起動を使わないときは、次の手順で毎回起動する。

1. ロボットPC：便箋とペンをセットして `WORKER.bat` をダブルクリック（または `START.bat worker`）。`y` で開始すると画面の表示が「待機中」になる。この黒い画面は閉じない
2. 画面の「ロボット」タブ →「位置合わせ」で、矢印でペン先を**便箋の書ける枠の左下の角**へ →「ここを原点（枠の左下）にする」
   - はじめてと、便箋を変えたときは、続けて右上の角へ動かして「ここを枠の右上にする」
   - 「枠をなぞる」で、ペンを上げたまま枠を確かめられる
3. みんな：「手紙を作る」→ プレビューを見て「依頼する」
4. 1枚書き終わったら、新しい便箋に替えて「紙を替えた」

この機体にはホーミング（決まった位置へ戻る機能）が無く、電源を入れたときの位置は当てになりません。
書き始める前に毎回「ここを原点にする」で、紙の角に合わせてください。

## 4. チャット通知（任意）

書き終わり・エラー・紙の交換待ちを Google Chat のスペースに知らせる。送り方は kinbot と同じ2通り。

**A. kinbot の名前で送る（おすすめ）**
1. kinbot の Railway の Variables から `GOOGLE_CHAT_SA_KEY` の値をコピーし、kinletter の Variables に同じ名前で入れる
2. 知らせたいスペースを Google Chat で開き、「アプリと統合」→「アプリを追加」で **kinbot** を追加する
3. そのスペースの URL（または `spaces/AAAA…`）を、kinletter の Variables の `KINLETTER_CHAT_SPACE` に入れる

**B. Webhook で送る**
1. スペースの「アプリと統合」→「Webhook」で URL を作る
2. その URL を `KINLETTER_CHAT_WEBHOOK` に入れる

画面の「ロボット」タブの「チャット通知」→「テスト送信」で確かめられる。
知らせる種類を絞るときは `KINLETTER_NOTIFY`（例 `done,error`。既定は `done,error,paper`）。

## うまくいかないとき

| 症状 | 見るところ |
| --- | --- |
| 画面が開かない | Railway の「Deployments」のログ。Variables の `KINLETTER_PASSWORD` と `KINLETTER_ROBOT_TOKEN` が入っているか |
| ロボットが「オフライン」のまま | ロボットPCで `START.bat`。`server_url` と `secrets\robot_token.txt` を確認 |
| デプロイのたびに一覧が消える | Volume が `/data` に付いているか |
| プレビューと実際の位置がずれる | worker を起動し直す（起動時に校正値をクラウドへ送る） |
| チャットが届かない | 「テスト送信」の失敗理由を見る。403/404 ならスペースに kinbot が追加されていない |
