# 設置と設定

[READMEに戻る](../README.md)

## APIキーの設定

会社用ComposeとLAN公開では `OCR_API_KEY` が必須です。単独構成の127.0.0.1では省略できます。初回は `openssl rand -hex 32` でキーを生成し、使用する `.env` の `OCR_API_KEY=` に設定します。LiteLLM用のキーとは分けてください。変更後は `docker compose up -d --wait` で反映します。

- ブラウザのログイン画面ではユーザー名に `ocr`、パスワードにAPIキーを入力します。
- APIは `X-API-Key` または `Authorization: Bearer` を使えます。以下のcurl例では、呼び出し元で `OCR_API_KEY` を環境変数に設定してください。Compose用の .env はシェルに自動で読み込まれません。
- キーが違う場合はHTTP 401です。認証なしで開けるのは稼働確認用の `GET /healthz` だけです。共有キーを持つ人は他の人の一時結果も閲覧・削除できます。社内LANではHTTPS対応の既存プロキシなどで通信を保護してください。

## 社内LANから使う場合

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

## 既存の共有ネットワークで使う場合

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

## ほかのコンテナから呼び出す

共有ネットワークに参加している別のコンテナは次のように呼び出せます。呼び出し元にもプロキシが設定されている場合は `NO_PROXY` に `figure-ocr` を追加してください。

```sh
curl -H "X-API-Key: $OCR_API_KEY" --noproxy figure-ocr -fsS -F file=@sample.pdf -F output=json http://figure-ocr:8000/v1/ocr
```

既定ではホスト側は127.0.0.1のみで待ち受けます。共有ネットワークではAPIキーを設定してください。専用ネットワークを使う場合のみ `OCR_SUBNET` でサブネットを変更できます。

更新は `git pull --ff-only` の後に同じ起動コマンドを実行します。停止は `docker compose down` です。単体版のComposeでは `docker compose` を `docker-compose` に読み替えてください。
