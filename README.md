# 文書と図表の抽出

本文は直接抽出し、スキャンにはOCRを使います。標準モードでは、図や表と判定した領域だけを切り出します。LiteLLMの設定は任意です。

## Dockerで起動する

Docker Compose v2以降を使います。Python、LibreOffice、Tesseract（日英）、AnyDoc、Heronはイメージに含まれます。GitHubからZIPを取得した場合は解凍したフォルダで作業してください。

```sh
git clone https://github.com/nekoDecember/figure-ocr.git
cd figure-ocr
```

### 既存の共有ネットワークで使う場合

初回だけ次の設定をします。既に `.env` がある場合は上書きせず、見本から必要な行を追記してください。

```sh
cp -n .env.company.example .env
docker network inspect bridge_common --format '{{.Name}}'
```

- 既存の `.env` でも `OCR_NETWORK=bridge_common` を指定してください。ネットワークは既存のものを指定してください。Composeは作成・削除しません。
- `COMPOSE_FILE=compose.company.yaml` を設定すると共有ネットワーク用の構成を使います。起動時に追加のオプションは不要です。
- 外向きの通信にプロキシが必要なら、シェルまたは `.env` に `HTTP_PROXY` と必要に応じて `HTTPS_PROXY` を設定します。小文字の設定が優先されます。HTTPS用を省略した場合はHTTP用を使います。ビルド時と実行時の両方に反映します。
- 同じネットワークのLiteLLMには `LITELLM_BASE_URL=http://litellm:4000/v1` のように指定します。別名なら `NO_PROXY` にホスト名を追加します。大文字と小文字の除外リストを結合し、localhost、figure-ocr、litellm などは常に除外します。
- 初回ビルドではDocker Hub、Debian、PyPI、Hugging Faceへの接続が必要です。ベースイメージの取得に失敗する場合はDocker Engine側のプロキシ設定も確認してください。ビルド中は共有ネットワークのDNS名に依存せず、ビルダーから到達できるプロキシを指定してください。

### APIキーの設定

会社用ComposeとLAN公開では `OCR_API_KEY` が必須です。単独構成の127.0.0.1では省略できます。初回は `openssl rand -hex 32` でキーを生成し、使用する `.env` の `OCR_API_KEY=` に設定します。LiteLLM用のキーとは分けてください。変更後は `docker compose up -d --wait` で反映します。

- ブラウザのログイン画面ではユーザー名に `ocr`、パスワードにAPIキーを入力します。
- APIは `X-API-Key` または `Authorization: Bearer` を使えます。以下のcurl例では、呼び出し元で `OCR_API_KEY` を環境変数に設定してください。Compose用の .env はシェルに自動で読み込まれません。
- キーが違う場合はHTTP 401です。認証なしで開けるのは稼働確認用の `GET /healthz` だけです。共有キーを持つ人は他の人の一時結果も閲覧・削除できます。社内LANではHTTPS対応の既存プロキシなどで通信を保護してください。

### 社内LANから使う場合

`bridge_common` はコンテナ間の通信用です。別のPCから使う場合は、Dockerホストに割り当てられた社内LAN側のIPv4アドレスを `.env` の `OCR_BIND_IP` に設定します。たとえばホストが `192.0.2.10` なら次のように設定します。例のIPは実際の値に置き換えてください。

```dotenv
COMPOSE_FILE=compose.company.yaml
OCR_NETWORK=bridge_common
OCR_BIND_IP=192.0.2.10
PORT=18765
```

以前の設定を使っている場合はネットワーク名も確認してください。`OCR_API_KEY` を必ず設定してください。共有キーを持つ人は他の人のジョブや一時保存中の結果も閲覧・削除できます。ホストのファイアウォールや既存の認証付きプロキシで、利用を許可した端末に接続を限定してください。

起動後、ホストと利用するPCの両方で画面とAPIを確認します。以下はPOSIXシェル用です。

```sh
base=http://192.0.2.10:18765
curl -H "X-API-Key: $OCR_API_KEY" --noproxy '*' -fsS "$base/" -o /dev/null
printf 'OCR test' | curl -H "X-API-Key: $OCR_API_KEY" --noproxy '*' -fsS -F 'file=@-;filename=test.txt' -F mode=fast "$base/v1/ocr"
```

画面は `$base/`、API仕様は `$base/docs` です。LAN側のIPだけで待ち受けると、ホスト自身からもそのIPでアクセスします。Docker EngineをWSL内で動かしている場合は、Windows側のLANアドレスを直接指定できないことがあります。Windows側の転送設定とファイアウォールも確認してください。

### 起動と更新

専用ネットワークで単独利用する場合は `.env` なしでここから始められます。

```sh
docker compose up -d --build --wait
```

[画面](http://127.0.0.1:18765/) ・ [API仕様](http://127.0.0.1:18765/docs)

共有ネットワークに参加している別のコンテナは次のように呼び出せます。呼び出し元にもプロキシが設定されている場合は `NO_PROXY` に `figure-ocr` を追加してください。

```sh
curl -H "X-API-Key: $OCR_API_KEY" --noproxy figure-ocr -fsS -F file=@sample.pdf -F output=json http://figure-ocr:8000/v1/ocr
```

既定ではホスト側は127.0.0.1のみで待ち受けます。共有ネットワークではAPIキーを設定してください。専用ネットワークを使う場合のみ `OCR_SUBNET` でサブネットを変更できます。

更新は `git pull --ff-only` の後に同じ起動コマンドを実行します。停止は `docker compose down` です。単体版のComposeでは `docker compose` を `docker-compose` に読み替えてください。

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

## APIと保存

### 読み取り精度と処理時間

- 標準・全ページモードでは小さな画像や文字認識の信頼度が低いページを拡大・コントラスト補正して読み直します。向きが疑わしい場合は90度ずつ回転し、最初の読み取りを含めて最大5回試します。再試行はローカル処理です。高速モードのOCRは1回です。
- JSON の `ocr_pages` にページ番号、Tesseractの単語信頼度の文字数加重平均 `confidence`、試行回数 `attempts`、反時計回りの補正角度 `rotation` を記録します。信頼度は実際の正答率ではありません。補正した場合、図表の座標は補正後の画像が基準です。
- 標準・全ページモードでは文字を直接抽出できるPDFの罫線付き表もセルに分けます。結合セル、複雑なレイアウト、罫線のない表では読み取りに限界があります。
- DOCX、XLSX、PPTXのグラフに保存された系列値を `source=cached` として取得します。数値文字列をそのまま保持し、取得できた場合は参照式も記録します。元のブックの再計算や外部リンクの取得は行いません。保存値が古い場合や未収録の場合があります。画像解析と保存値は別ブロックなので、同じグラフを二重集計しないでください。

### 1回のリクエストでMarkdownを取得する

```sh
curl -H "X-API-Key: $OCR_API_KEY" -fsS -F file=@sample.pdf -F mode=standard \
  http://127.0.0.1:18765/v1/ocr
```

成功時は HTTP 200 です。フォームの `output` で形式を指定します。既定のモードは standard です。

| output | 内容 | 非同期での取得先 |
|---|---|---|
| markdown（既定） | 本文、図表の説明、数値表。画像の埋め込みなし | GET /results/{id}/markdown |
| json | Wiki取り込み用のブロックJSON | GET /results/{id}?output=json |
| text | 見出し記号などを省いた検索用テキスト | GET /results/{id}/text |
| zip | content.json、画像を相対参照するcontent.md、切り出したPNG | GET /results/{id}/download |

### Wikiに取り込む

```sh
curl -H "X-API-Key: $OCR_API_KEY" -fsS -F file=@sample.pdf -F output=json \
  http://127.0.0.1:18765/v1/ocr
```

`schema_version` は `1.1` です。文書の情報は `document` に、読み取り順の要素は `blocks` に入ります。警告は文書と各ブロックの `warnings` を確認してください。

- `document.id` は原本のSHA-256です。改訂をまたぐ論理IDはWiki側で管理してください。filename、format、title、page_count も返します。タイトルは最初の見出し、なければ拡張子を除いたファイル名です。
- `blocks[].id` は出力内の連番です。出典をたどるには、取り込み時のJSONを保存し、文書IDとブロックIDを組み合わせます。解析モードやバージョンで分割位置が変わる場合があります。
- `type` は heading、paragraph、code、table、chart、diagram、picture、page です。本文は content に入ります。Markdown形式の見出しは level と parent で階層を表します。PDFの見出し階層は推測しません。
- `page` は1始まりです。Officeの描画結果はLibreOffice変換後のページです。AnyDocの本文など位置が分からない要素は null です。bbox は左上原点で左、上、右、下の順です。PDF本文は pt と page_size、図表は px と image_size を使います。
- `extraction` は native（直接抽出）、ocr、vision_llm（画像のAI解釈）、layout（領域検出のみ）です。図表の asset はZIP内のパスです。画像を残す場合は最初からZIPを取得してください。
- `data` は表の rows、グラフの series、構成図の nodes と edges などです。`texts` は画像内の文字、`measurements` はスケールバーなどから換算した推定寸法と根拠です。三角図など2軸で表せない図の値は `rows` に入ります。スキャンや画像では、ローカルの文字認識と画像解析で同じ単位の数値が食い違うと `warnings` に両方の値を記録します。すべての誤読を検出するものではありません。画像解析では各点の source を printed、estimated、unknown に分けるようモデルに指示します。モデルの応答によって項目が欠ける場合があります。LiteLLM未設定時は図表の解釈は付きません。
- 非同期の GET /results/{id} は従来のJSONです。プレビューには preview=true を追加します。プレビューでは図表解析がまだ終わっていない場合があります。

- X-Warning-Count は警告の件数です。詳細はJSONで確認できます。
- 待ち時間は既定で300秒です。フォームの timeout で1〜3600秒を指定できます。待ち時間を超えても処理は続き、HTTP 202 とジョブID、指定した形式の取得先 result_url を含むJSONを返します。自動保存時はHTTP 200を確認してください。
- GET /results/{id}/markdown で未取得のMarkdownを取得できます。

### 非同期で登録して結果を取得する

```sh
base=http://127.0.0.1:18765
curl -H "X-API-Key: $OCR_API_KEY" -fsS "$base/sample.pdf" -o sample.pdf
curl -H "X-API-Key: $OCR_API_KEY" -F file=@sample.pdf -F mode=standard "$base/parse"
# 応答のidを指定
id=...
curl -H "X-API-Key: $OCR_API_KEY" "$base/jobs/$id"
curl -H "X-API-Key: $OCR_API_KEY" "$base/results/$id?preview=true"
curl -H "X-API-Key: $OCR_API_KEY" -f "$base/results/$id/download" -o result.zip
```

1ファイル50 MiB、PDFは250ページまで。対象は .doc .docx .ppt .pptx .xls .xlsx .pdf .jpg .jpeg .png .webp .bmp .tif .tiff .md .txt .csv です。

### 保存期間

Composeでは一時領域を使います。原本は処理終了時に削除し、文書と画像の解析結果をキャッシュしません。コンテナの停止でジョブも消えます。旧版の名前付きボリュームは切り離し、過去のデータは自動削除しません。

- 同期APIは応答を作成した時点で結果と履歴を削除します。通信が切れた場合は再送が必要です。
- 非同期とHTTP 202の結果は、完了後にJSON・Markdown・テキスト・ZIPのどれかを取得すると削除します。削除後は404になります。複数形式が必要ならZIPを選んでください。
- 画面やJSONの ?preview=true はプレビューです。未取得の結果と失敗履歴は完了から10分後にワーカーが削除します。他の処理中は削除が遅れることがあります。DELETE /jobs/{id} で完了・失敗したジョブをすぐに削除できます。

seconds.extract_total はOCR・領域検出を含む抽出時間です。seconds.llm は別計測です。初回はモデル読込時間を含みます。画像単位のusageは接続先が返す場合のみ記録します。推定値には estimated を付けるよう指示しますが、数値の正確さは保証されません。原図と照合してください。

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
