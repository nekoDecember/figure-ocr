# APIの詳細

[READMEに戻る](../README.md)

## 読み取り精度と処理時間

- 標準・全ページモードでは小さな画像や文字認識の信頼度が低いページを拡大・コントラスト補正して読み直します。向きが疑わしい場合は90度ずつ回転し、最初の読み取りを含めて最大5回試します。再試行はローカル処理です。高速モードのOCRは1回です。
- JSON の `ocr_pages` にページ番号、Tesseractの単語信頼度の文字数加重平均 `confidence`、試行回数 `attempts`、反時計回りの補正角度 `rotation` を記録します。信頼度は実際の正答率ではありません。補正した場合、図表の座標は補正後の画像が基準です。
- 標準・全ページモードでは文字を直接抽出できるPDFの罫線付き表もセルに分けます。結合セル、複雑なレイアウト、罫線のない表では読み取りに限界があります。
- DOCX、XLSX、PPTXのグラフに保存された系列値を `source=cached` として取得します。数値文字列をそのまま保持し、取得できた場合は参照式も記録します。元のブックの再計算や外部リンクの取得は行いません。保存値が古い場合や未収録の場合があります。画像解析と保存値は別ブロックなので、同じグラフを二重集計しないでください。

## 1回のリクエストでMarkdownを取得する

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

## Wikiに取り込む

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

## 非同期で登録して結果を取得する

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

## 保存期間

Composeでは一時領域を使います。原本は処理終了時に削除し、文書と画像の解析結果をキャッシュしません。コンテナの停止でジョブも消えます。旧版の名前付きボリュームは切り離し、過去のデータは自動削除しません。

- 同期APIは応答を作成した時点で結果と履歴を削除します。通信が切れた場合は再送が必要です。
- 非同期とHTTP 202の結果は、完了後にJSON・Markdown・テキスト・ZIPのどれかを取得すると削除します。削除後は404になります。複数形式が必要ならZIPを選んでください。
- 画面やJSONの ?preview=true はプレビューです。未取得の結果と失敗履歴は完了から10分後にワーカーが削除します。他の処理中は削除が遅れることがあります。DELETE /jobs/{id} で完了・失敗したジョブをすぐに削除できます。

seconds.extract_total はOCR・領域検出を含む抽出時間です。seconds.llm は別計測です。初回はモデル読込時間を含みます。画像単位のusageは接続先が返す場合のみ記録します。推定値には estimated を付けるよう指示しますが、数値の正確さは保証されません。原図と照合してください。
