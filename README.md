# 文書と図表の抽出

本文は直接抽出し、スキャンにはOCRを使います。標準モードでは、図や表と判定した領域だけを切り出します。LiteLLMの設定は任意です。

## GitHubから起動する

リポジトリにアクセスできるアカウントでGitHubに認証し、Docker Composeを用意します。GitHubの「Code」からZIPで取得した場合は、解凍したフォルダで最後のコマンドだけを実行します。

Python、LibreOffice、Tesseract（日英）、AnyDoc、PyMuPDF、HeronのONNXモデルはイメージに含まれます。初回ビルドにはインターネット接続が必要です。

```sh
git clone https://github.com/nekoDecember/figure-ocr.git
cd figure-ocr
docker compose up -d --build --wait
```

単体版のComposeを使う環境では、以下のコマンドも含めて `docker compose` を `docker-compose` に読み替えてください。

[画面](http://127.0.0.1:18765/)でサンプルPDFをダウンロードして標準モードで解析します。[API仕様](http://127.0.0.1:18765/docs)も利用できます。認証はなく、初期設定はホスト内に限定しています。信頼できる資料だけを使ってください。Dockerの既存ネットワークと重なる場合は .env の OCR_SUBNET で別の空き範囲を指定できます。

## 解析モード

|モード|処理|LiteLLM設定時の送信内容|
|---|---|---|
|高速 fast|本文を抽出。スキャンや画像にはOCRを実行|なし|
|標準 standard|図や表の候補をHeronで検出。図形のないテキストPDFでは検出を省略|切り出した図や表|
|全ページ full|ページ全体を画像化。検出漏れの確認用|各ページ全体|

MD、TXT、CSVは文字だけを読み込みます。参照先の画像は取得しません。OfficeはAnyDocで本文を抽出し、必要な場合にLibreOfficeでPDF化します。高速モードではOfficeの埋め込み画像をOCRしません。標準では写真やロゴ、本文を含む領域が図として送信される場合があります。印刷範囲やフォントによってOfficeの見た目が変わることがあります。

## 画像解析を有効にする

接続先は利用者が管理する既存のLiteLLMまたはOpenAI互換APIです。モデル自体は同梱しません。.env.example を .env にコピーし、接続先と必要な場合はキーを設定してから `docker compose up -d --wait` で反映します。

- LITELLM_BASE_URL にはコンテナから到達できるURLを指定します。例は http://host.docker.internal:4000/v1 です。Colimaの場合は host.lima.internal 等、環境に合わせて変更してください。末尾に /chat/completions が追加されます。
- LITELLM_API_KEY に認証キーを設定します。キーを画面や結果に記録しません。
- LITELLM_MODEL は画像を受け取れるモデルの登録名です。初期値は gpt6.2-terra です。

設定後は、処理済みの履歴から画像だけ再送できます。再解析は画像キャッシュを使わず、新しいジョブを作ります。送信先の料金とデータの取り扱いを確認してください。未設定なら検出画像を保存するだけです。

## APIと保存

### 1回のリクエストでMarkdownを取得する

```sh
curl -fsS -F file=@sample.pdf -F mode=standard \
  http://127.0.0.1:18765/v1/ocr
```

成功時は HTTP 200 で本文を直接返します（text/markdown、UTF-8）。mode は省略すると standard です。output=markdown も指定できます。生成した図表のリンクはAPIサーバーのルートからの相対パスです。画像も手元に保存する場合はZIPを使ってください。

- X-Job-Id にジョブIDが入ります。X-Warning-Count が1以上なら GET /results/{id} の warnings で図表解析の失敗などを確認できます。
- 待ち時間は既定で300秒です。フォームの timeout で1〜3600秒を指定できます。待ち時間を超えても処理は続き、HTTP 202 とジョブID、markdown_url を含むJSONを返します。自動保存時はHTTP 200を確認してください。
- GET /results/{id}/markdown で過去のジョブも取得できます。処理中は409、解析失敗時は422、存在しないIDは404です。

### 非同期で登録して結果を取得する

```sh
base=http://127.0.0.1:18765
curl -fsS "$base/sample.pdf" -o sample.pdf
curl -F file=@sample.pdf -F mode=standard "$base/parse"
# 応答のidを指定
id=...
curl "$base/jobs/$id"
curl "$base/results/$id"
curl -f "$base/results/$id/download" -o result.zip
curl -X POST "$base/reanalyze?id=$id"
```

1ファイル50 MiBまで。PDFは250ページまで。SQLiteと単一ワーカーで順番に処理し、再起動後は中断したジョブを先頭から再実行します。本文抽出後は画像解析中でもJSONを取得できます。ZIPにはcontent.md、content.jsonと切り出したPNGを収めます。Officeでは本文の後にページ別の図表をまとめます。PDFでは各ページ末尾に図表を置きます。原本と処理結果、画像解析キャッシュは名前付きボリュームに残り、自動削除しません。

seconds.extract_total はOCR・領域検出を含む抽出時間です。seconds.llm は別計測です。初回はモデル読込時間を含みます。画像単位のusageは接続先が返す場合のみ記録します。推定値には estimated を付けるよう指示しますが、数値の正確さは保証されません。原図と照合してください。

## 動作確認

```sh
docker compose exec -T parser python verify.py
docker compose exec -T parser python test_api.py
docker compose ps
docker compose logs --tail 30
docker compose down
```

テストは合成したグラフ、画像、Office文書、Markdownを使い、外部LLMへの通信は模擬します。停止後もボリュームは残ります。
