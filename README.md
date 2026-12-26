# Figure OCR

**PDF、Office文書、画像を、AIが読みやすい文章とデータに変換するツールです。** 手元のDockerで動き、画面とAPIの両方から使えます。

## 何のために使うか

報告書や技術資料をAIに読ませるとき、文字だけを取り出すと、グラフ、表、構成図の内容が抜け落ちます。スキャンした文書では、文字も取り出せません。

Figure OCRは、本文を取り出し、図や表の部分だけを切り出してAIに読ませ、読み順のとおりに1つの結果へまとめます。たとえば次の用途に使えます。

- 社内資料や報告書を、AIへの質問や要約に使える形にする
- グラフの値や表の中身を、データとして取り出す
- Wikiや検索システムに、出典のページ付きで取り込む

**AI解析の設定は任意です。** 設定しない場合、文書は外部に送信されません。本文、スキャンの文字、罫線付きの表は読み取れますが、グラフや構成図の中身は解釈されず、画像として切り出すだけになります。

## 使い方

### 1. 起動する

Docker Compose v2以降が必要です。Python、LibreOffice、Tesseract（日英）などはイメージに含まれます。初回はダウンロードに時間がかかります。

```sh
git clone https://github.com/nekoDecember/figure-ocr.git
cd figure-ocr
docker compose up -d --build --wait
```

### 2. 文書を変換する

ブラウザで [http://127.0.0.1:18765/](http://127.0.0.1:18765/) を開き、ファイルを入れます。コマンドからも変換できます。

```sh
curl -fsS -F file=@sample.pdf http://127.0.0.1:18765/v1/ocr > sample.md
```

試す文書がなければ、[合成した見本のPDF](http://127.0.0.1:18765/sample.pdf)を起動後にダウンロードできます。

| 指定 | 選べるもの |
|---|---|
| `-F output=` | `markdown`（既定）、`json`、`text`、`zip`（画像つき） |
| `-F mode=` | `fast`、`standard`（既定）、`full`。違いは[解析モード](#解析モード) |

対応形式は .pdf .doc .docx .ppt .pptx .xls .xlsx .jpg .jpeg .png .webp .bmp .tif .tiff .md .txt .csv です。1ファイル50 MiB、PDFは250ページまで使えます。

### 3. 図表もAIに読ませる（任意）

`.env.example` を `.env` にコピーし、OpenAI互換APIの接続先とキーを書いて、起動し直します。

```sh
cp -n .env.example .env
docker compose up -d --wait
```

**設定すると、切り出した図や表の画像が接続先に送信されます。** 設定項目は[画像解析を有効にする](#画像解析を有効にする)にあります。

## 詳しい説明

- [設置と設定](docs/setup.md): APIキー、社内LANでの利用、プロキシ、共有ネットワーク
- [APIの詳細](docs/api.md): 出力形式、JSONの構造、非同期での利用、保存期間
- API仕様の画面: 起動後に [http://127.0.0.1:18765/docs](http://127.0.0.1:18765/docs)

取り出した結果から事例や原因のつながりを整理し、数えられる表にするツールは [Figure OCR Knowledge](https://github.com/nekoDecember/figure-ocr-knowledge) です。

## 読み取りの限界

- AIが読んだ数値は、正しいとは限りません。目盛りから読んだ値には推定の印を付けるよう指示していますが、大事な値は原図と照合してください。
- 手元の文字認識とAIの読み取りで数値が食い違うと警告します。すべての誤読は検出できません。
- 結合セル、複雑なレイアウト、罫線のない表は、うまく分けられないことがあります。

## 解析モード

|モード|処理|LiteLLM設定時の送信内容|
|---|---|---|
|高速 fast|本文を抽出。スキャンや画像にはOCRを実行|なし|
|標準 standard|図や表の候補をHeronで検出。図形のないテキストPDFでは検出を省略|切り出した図や表|
|全ページ full|ページ全体を画像化。検出漏れの確認用|各ページ全体|

MD、TXT、CSVは文字だけを読み込みます。参照先の画像は取得しません。OfficeはAnyDocで本文を抽出し、必要な場合にLibreOfficeでPDF化します。高速モードではOfficeの埋め込み画像をOCRしません。標準では写真やロゴ、本文を含む領域が図として送信される場合があります。印刷範囲やフォントによってOfficeの見た目が変わることがあります。

## 画像解析を有効にする

接続先は利用者が管理する既存のLiteLLMまたはOpenAI互換APIです。モデル自体は同梱しません。既存の .env を使うか、なければ .env.example を .env にコピーし、接続先と必要な場合はキーを設定してから `docker compose up -d --wait` で反映します。

- LITELLM_BASE_URL にはコンテナから到達できるURLを指定します。例は http://host.docker.internal:4000/v1 です。Colimaの場合は host.lima.internal 等、環境に合わせて変更してください。末尾に /chat/completions が追加されます。
- LITELLM_API_KEY に認証キーを設定します。キーを画面や結果に記録しません。
- LITELLM_MODEL は画像を受け取れるモデルの登録名です。初期値は gpt-6.1-terra です。

未取得の画像は再解析できます。外部LLMでの保存については接続先の設定を確認してください。

## 更新と停止

更新は `git pull --ff-only` の後に `docker compose up -d --build --wait` を実行します。停止は `docker compose down` です。単体版のComposeでは `docker compose` を `docker-compose` に読み替えてください。

## 動作確認

```sh
docker compose exec -T parser python verify.py
docker compose exec -T parser python test_api.py
docker compose exec -T parser python benchmark.py
docker compose ps
docker compose logs --tail 30
docker compose down
```

テストは合成したグラフ、画像、Office文書、Markdownを使い、外部LLMへの通信は模擬します。
