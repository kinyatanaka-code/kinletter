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
5. その URL を開き、名前と合言葉で入れれば完成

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

- ロボットPC：紙とペンをセットし、原点を合わせて（電源OFF→ヘッドを便箋の左下へ→電源ON）、`START.bat worker`
- みんな：Railway の URL を開いて「手紙を作る」→ プレビューを見て「依頼する」
- 1枚書き終わったら、画面の「ロボット」タブで「紙を替えた」

## うまくいかないとき

| 症状 | 見るところ |
| --- | --- |
| 画面が開かない | Railway の「Deployments」のログ。Variables の `KINLETTER_PASSWORD` と `KINLETTER_ROBOT_TOKEN` が入っているか |
| ロボットが「オフライン」のまま | ロボットPCで `START.bat`。`server_url` と `secrets\robot_token.txt` を確認 |
| デプロイのたびに一覧が消える | Volume が `/data` に付いているか |
| プレビューと実際の位置がずれる | worker を起動し直す（起動時に校正値をクラウドへ送る） |
