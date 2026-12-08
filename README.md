# Paper Reader

**論文PDFからタイトルと本文を抽出し、日本語に翻訳して、ブラウザの音声合成機能で読み上げるWebアプリケーション。**

Python（FastAPI）製のため、一般的なLinuxサーバー上で動作します。**Docker・GPU・LM Studio・独自のLLMサーバーは不要**です。標準構成ではPDF解析をサーバー側、翻訳と音声再生を利用者のブラウザ側で実行します。

> [!IMPORTANT]
> **翻訳は常に動くとは限りません。** 標準のブラウザ翻訳には対応するデスクトップブラウザとHTTPS（または`localhost`）が必要です。非対応環境では、別途用意したLibreTranslate APIを使用できます。Paper Reader自体には翻訳エンジンや音声ファイル生成サーバーは同梱されていません。

## 主な機能

- 論文PDFをドラッグ＆ドロップでアップロード（最大 **30 MB**、最大 **160ページ**）
- タイトル・本文の抽出と、原文／日本語訳の並列表示
- 本文の英語→日本語翻訳：ブラウザの`Translator` API、または外部LibreTranslate（任意）
- `speechSynthesis`による原文・日本語訳の読み上げ（音声・速度・再生・一時停止・停止）
- JSON / TXT形式で結果を保存
- 必要に応じてGROBID APIへPDF解析を切り替え可能

**制約：** 標準の`pypdf`方式はレイアウトを推定する簡易解析です。2段組、複雑な図表、数式、タイトル位置、本文の境界は誤認することがあります。**画像スキャンPDFのOCRには未対応**です。パスワード付きPDFも非対応です。ブラウザに日本語・英語の読み上げ音声がない場合、再生できないことがあります。

## 動作構成

```text
利用者のブラウザ (HTTPS)
  ├─ PDFアップロード ───────→ Linuxサーバー
  │                               └─ FastAPI + pypdf (タイトル・本文抽出)
  ├─ 抽出したテキストを受信 ←───────┘
  ├─ Translator API (対応ブラウザ上で英→日翻訳)
  ├─ speechSynthesis (端末側で音声再生)
  └─ JSON / TXTダウンロード

任意: Linuxサーバー → GROBID API / LibreTranslate API
```

## 動作要件

- Linux：Debian / Ubuntu / Raspberry Pi OSなど（その他のディストリビューションでもPython環境があれば使用可能）
- **Python 3.10以上推奨**、`python3-venv`と`pip`
- systemd（常時起動する場合）
- Nginxなどのリバースプロキシ（HTTPS公開する場合）
- 対応ブラウザ：デスクトップ版Chromeなど、`Translator` APIを利用できるもの。読み上げにはWeb Speech APIが必要

> PDF解析そのものはCPUで動作します。RAM使用量はPDFの内容や同時アクセス数によって変動します。メモリの少ないサーバーでは少数ユーザーから試してください。

## 1. Linuxにインストール（Docker不要・推奨）

以下は **Debian / Ubuntu / Raspberry Pi OS** の例です。ソースコードのルートに`requirements.txt`と`app/`があることを前提としています。

### 1-1. 依存パッケージ

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip curl
python3 --version
```

Fedora / RHEL系では、利用可能なPythonに合わせて次のようにインストールします。

```bash
sudo dnf install -y git python3 python3-pip curl
```

### 1-2. ソースコードを配置

GitHubに公開したリポジトリからクローンする場合（**URLは自分のリポジトリに置き換えてください**）：

```bash
sudo git clone https://github.com/USERNAME/REPOSITORY.git /opt/paper-reader
cd /opt/paper-reader
```

すでにソース一式をサーバーに配置済みなら、次のコマンドで `/opt/paper-reader` にコピーできます（**ソースコードがあるディレクトリ内から実行**）。

```bash
sudo mkdir -p /opt/paper-reader
sudo cp -a app requirements.txt /opt/paper-reader/
cd /opt/paper-reader
```

### 1-3. Python仮想環境

```bash
sudo python3 -m venv /opt/paper-reader/.venv
sudo /opt/paper-reader/.venv/bin/python -m pip install --upgrade pip
sudo /opt/paper-reader/.venv/bin/python -m pip install -r /opt/paper-reader/requirements.txt
```

> システム全体に`sudo pip install`を実行せず、仮想環境（`.venv`）にインストールします。

### 1-4. 手動で起動して確認

```bash
cd /opt/paper-reader
/opt/paper-reader/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8501
```

別の端末で、サーバー自身から確認します。

```bash
curl http://127.0.0.1:8501/api/health
```

既定構成なら、概ね次のような応答になります。

```json
{
  "extraction": true,
  "backend_translation": false,
  "extraction_engine": "pypdf"
}
```

`backend_translation: false`は**異常ではありません**。ブラウザ内翻訳はサーバー側APIではないため、このフィールドで判定されません。終了する場合は実行端末で`Ctrl+C`を押します。

## 2. systemdで常時起動

本番運用では管理者権限でWebアプリを実行せず、専用のサービスユーザーで動かします。

### 2-1. サービスユーザーと設定ファイル

```bash
sudo useradd --system --no-create-home --shell /usr/sbin/nologin paperreader
```

すでに`paperreader`ユーザーが存在している場合は、この操作は不要です。

```bash
sudo tee /etc/paper-reader.env > /dev/null <<'EOF_ENV'
EXTRACTION_ENGINE=pypdf
TRANSLATION_PROVIDER=browser
# GROBID_URL=http://127.0.0.1:8070
# LIBRETRANSLATE_URL=http://127.0.0.1:5000
# LIBRETRANSLATE_API_KEY=
EOF_ENV
sudo chown root:root /etc/paper-reader.env
sudo chmod 600 /etc/paper-reader.env
```

### 2-2. systemdサービスを作成

```bash
sudo tee /etc/systemd/system/paper-reader.service > /dev/null <<'EOF_SERVICE'
[Unit]
Description=Paper Reader Web Application
After=network.target

[Service]
Type=simple
User=paperreader
Group=paperreader
WorkingDirectory=/opt/paper-reader
EnvironmentFile=/etc/paper-reader.env
ExecStart=/opt/paper-reader/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8501
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF_SERVICE

sudo systemctl daemon-reload
sudo systemctl enable --now paper-reader
sudo systemctl status paper-reader --no-pager
```

稼働状況・ログ・再起動：

```bash
sudo systemctl status paper-reader
sudo journalctl -u paper-reader -f
sudo systemctl restart paper-reader
sudo systemctl stop paper-reader
```

設定を変更したら`sudo systemctl restart paper-reader`で反映します。

## 3. Webからアクセスする

### A. まずはSSHトンネルで試す（HTTPS設定不要）

Webアプリは既定でサーバーの`127.0.0.1:8501`にのみ待ち受けます。手元のPCから次を実行すると、安全に動作確認できます。

```bash
ssh -L 8501:127.0.0.1:8501 USER@SERVER
```

ブラウザで **http://localhost:8501/** を開きます。`USER`と`SERVER`は接続先に置き換えます。対応するブラウザでは`localhost`は安全なコンテキストとして扱われます。

### B. NginxでHTTPS公開する（一般的なLinuxサーバー）

Nginxの**既存のHTTPS `server { ... }`** 内に以下を追加すると、`https://YOUR_DOMAIN/paper-reader/`からアクセスできます。

```nginx
location = /paper-reader {
    return 301 /paper-reader/;
}

location /paper-reader/ {
    client_max_body_size 32m;
    proxy_pass http://127.0.0.1:8501/;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 600s;
    proxy_send_timeout 600s;
    proxy_buffering off;
    proxy_cache off;
}
```

既存のサイト設定を残したまま、追加した`location`だけがPaper Readerに転送されます。`proxy_pass`の**末尾の`/`は削除しないでください**。アプリ内で相対パスを使用しているため、`/paper-reader/`配下で動作します。

```bash
sudo nginx -t
sudo systemctl reload nginx
```

HTTPS証明書やドメインの設定は、Nginx側で別途用意してください。**HTTPで単にLAN公開するとブラウザ翻訳APIが動かない場合があります。** Nginxが別のコンテナ内にある場合、コンテナ内の`127.0.0.1`はホストLinuxを指しません。その場合はネットワーク接続先を変更する必要があります。

### C. Tailscale利用時（任意）

Tailscaleが導入されている場合は、既存のServe / Funnel設定を確認した上で、必要なら新しいHTTPSポートをTailnet内に追加できます。

```bash
sudo tailscale serve status
sudo tailscale serve --bg --https=8501 http://127.0.0.1:8501
sudo tailscale serve status
```

アクセス例：`https://YOUR_HOST.YOUR_TAILNET.ts.net:8501/`

**注意：** `tailscale funnel`はインターネット公開、`tailscale serve`は原則Tailnet内向けです。既存の443番設定などを不用意にリセットしないでください。公開の範囲は`tailscale serve status`で必ず確認してください。

## 4. 翻訳方式を変更する（任意）

### 標準：ブラウザのTranslator API

追加サーバー不要です。設定は次のとおりです。

```dotenv
TRANSLATION_PROVIDER=browser
```

対応するデスクトップ版Chromeなどで、**HTTPS**または**`http://localhost`**から開いてください。英語→日本語の言語ペアが利用できる必要があります。初回はブラウザが翻訳用言語パックをダウンロードすることがあり、利用者によるボタン操作が必要な場合もあります。ブラウザ／OS／端末の対応状況に依存します。

### 代替：LibreTranslate API

非対応ブラウザで翻訳する場合は、**別途稼働している**LibreTranslateのエンドポイントを設定します。`/etc/paper-reader.env`を編集：

```dotenv
TRANSLATION_PROVIDER=libretranslate
LIBRETRANSLATE_URL=http://127.0.0.1:5000
LIBRETRANSLATE_API_KEY=
```

```bash
sudo systemctl restart paper-reader
```

LibreTranslateのインストールやサービス提供はPaper Readerには含まれていません。公開APIの場合、キー・課金・レート制限・データの扱いが提供者により異なります。非公開論文を外部サービスへ送信しないでください（送信前に利用条件を確認してください）。

### 代替：GROBIDによる本文構造抽出

より学術論文の構造を重視する場合は、別途用意したGROBIDサーバーを利用できます。

```dotenv
EXTRACTION_ENGINE=grobid
GROBID_URL=http://127.0.0.1:8070
```

指定先はアクセス可能な実際のURLに変更し、サービスを再起動してください。GROBIDはRAMの少ないLinuxサーバーに同居させる必要はありません。

## 5. API

| Method | Endpoint | 説明 |
| --- | --- | --- |
| `GET` | `/` | Web UI |
| `GET` | `/api/health` | PDF抽出方式などの状態 |
| `GET` | `/api/config` | Web UI用設定 |
| `POST` | `/api/extract` | `pdf`フィールドにPDFを添付してタイトルと本文を抽出 |
| `POST` | `/api/translate` | LibreTranslate設定時に翻訳をストリーミング出力 |
| `GET` | `/api/docs` | FastAPIのAPIドキュメント |

抽出のCLI例：

```bash
curl -X POST \
  -F "pdf=@paper.pdf;type=application/pdf" \
  http://127.0.0.1:8501/api/extract
```

出力には`title`、`body`、`blocks`、`characters`、`paragraph_count`、`engine`などが含まれます。

## 6. 更新・テスト

Gitで導入した場合：

```bash
sudo git -C /opt/paper-reader pull --ff-only
sudo /opt/paper-reader/.venv/bin/python -m pip install -r /opt/paper-reader/requirements.txt
sudo systemctl restart paper-reader
```

開発用テストを実行する場合は、追加のテスト依存パッケージを導入します。

```bash
sudo /opt/paper-reader/.venv/bin/python -m pip install pytest pytest-asyncio reportlab
cd /opt/paper-reader
/opt/paper-reader/.venv/bin/python -m pytest -q
```

## 7. トラブルシューティング

| 症状 | 確認事項 |
| --- | --- |
| `docker: command not found` | Dockerは不要です。上記のPython + systemd方式で起動してください。 |
| `No module named uvicorn` | `.venv/bin/python -m pip install -r requirements.txt`を実行したか確認してください。 |
| `502 Bad Gateway` | `systemctl status paper-reader`、`journalctl -u paper-reader -n 100`を確認してください。 |
| 翻訳が利用できない | HTTPSまたは`localhost`か、ブラウザの`Translator` APIと言語ペアが対応しているかを確認してください。 |
| PDFから本文を抽出できない | PDFが画像スキャン型でないかを確認してください。OCRは未実装です。 |
| 2段組の文章が前後する | `pypdf`の制限です。GROBIDへの切り替えを検討してください。 |
| 読み上げができない | ブラウザが`speechSynthesis`に対応し、OSに対応音声があるか確認してください。 |
| `/paper-reader/`で404 | Nginxの`proxy_pass`末尾の`/`と、リバースプロキシの設定を確認してください。 |
| 外部から接続できない | アプリは`127.0.0.1`待受です。Nginx、SSHトンネル、Tailscaleなどを経由してください。 |

## セキュリティ上の注意

- **この版にはログイン認証、利用者ごとの権限管理、APIレート制限がありません。** インターネットへの無認証公開は推奨しません。
- アプリはPDFの一時処理を行います。機密文書を扱う場合はサーバーと通信経路、外部翻訳先の管理を行ってください。
- PDFの抽出と翻訳は内容の完全性・正確性を保証しません。研究で引用する場合は元PDFと照合してください。
- 使用するPDFや論文の権利、利用規約に従ってください。

## 参考資料

- [Chrome Translator API](https://developer.chrome.com/docs/ai/translator-api)
- [Web Speech API / SpeechSynthesis](https://developer.mozilla.org/en-US/docs/Web/API/SpeechSynthesis)
- [pypdf](https://pypdf.readthedocs.io/)
- [FastAPI](https://fastapi.tiangolo.com/)
- [LibreTranslate](https://docs.libretranslate.com/)
- [GROBID](https://grobid.readthedocs.io/)
- [NGINX Reverse Proxy](https://docs.nginx.com/nginx/admin-guide/web-server/reverse-proxy/)
