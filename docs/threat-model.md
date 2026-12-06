# Strata Bridge の脅威モデル

Strata Bridge は、信頼できる利用者だけが使うホストで運用する。信頼できる Strata の実行設定を使い、デスクトップユーザーの権限でモデルサーバーを動かす。共有する場合、tailnet のアクセス制御と Strata の API 認証がどちらも必要になる。共有プロキシ自体は API 認証を強制せず、Strata の非認証エンドポイントも転送し得る。

## 保護対象と信頼境界

| 保護対象 | 誰が、どこまでアクセスできるか |
| --- | --- |
| ホスト共通の API キーとペアリング先の鍵のコピー | サービスユーザーと信頼した実行ファイルが鍵を扱う。同じ UID のプロセスと管理者から鍵を隔離する仕組みはない。ペアリング先はホスト共通鍵を得るため、モデル単位・利用者単位の鍵による制限はない。 |
| モデルサーバーと推論データ、GPU・RAM | 別のローカルユーザーやローカルプロセスも loopback に接続できる。共有中は、tailnet のポリシーで許可された端末・利用者も HTTPS 経由で接続できる。到達できることと API キーの所持は別の条件。 |
| `~/.config` の鍵・共有設定・ユーザーユニット・更新フック、`~/.local/state` のレジストリ・ポート表・派生設定 | ホーム、親ディレクトリ、ユーザーの systemd マネージャー、プラグインの配置先はユーザーが管理する。悪意ある run config は、起動時・リクエスト処理時にユーザー権限で動くコードや、子プロセス、書き込み先を指定できる設定として扱う。 |

## API キーの保存と受け渡し

- `ensure_key` は `~/.config/omarchy/agent-local/key` を使う。初回は親ディレクトリを `0700` 指定で作り、同じディレクトリ内の一時ファイルに乱数を生成して `0600` にし、ハードリンクで公開する。ブリッジ同士の同時作成では既にある鍵が優先される。既存ファイルも `0600` にするが、既存ディレクトリの権限は補正しない。インストール済みエンジンの `ensure_key` は置換型の書き込みを使うため、エンジンとブリッジが同時に初回作成する場合までこの保証は及ばない。鍵のパスはシンボリックリンクをたどるため、ホームと親ディレクトリの管理が前提となる。 [ブリッジの実装](../bin/strata-bridge) · [同時作成テスト](../tests/test_bridge_unit.py)
- 生成ユニットの `ExecStart` はヘルパーとモデル ID を指定する。`cmd_run` は鍵を `STRATA_API_KEY` に設定して `execve` するため、ブリッジの通常経路では共有鍵をユニットや Strata の引数に書かない。`0600` の派生 JSON は共有鍵を書き込まず、元の設定のトップレベルから `api_key` と `api_keys` を削除する。他のフィールドは引き継ぐため、別の認証情報が含まれる場合は派生設定にも残る。上流 Strata は推論エンジンの環境を親の環境から作る経路があり、鍵を含む環境とプロセスのメモリも保護対象になる。 [ブリッジの実装](../bin/strata-bridge) · [Strata の子プロセス環境](https://github.com/Niko1221/Strata/blob/f60fcb314f0e6e58f0609fbcd1b1e83eb263e800/terminal/serve/server.py#L4392-L4424)
- ブリッジの通常の起動・準備完了メッセージには鍵を含めない。上流のエラーや子プロセス出力、実機の `/proc/*/cmdline` と `/proc/*/environ`、journal、クラッシュレポートは未検証。ユニットにはコアダンプを抑止する明示設定がない。テストは一時 HOME の鍵を使う。並行生成の子プロセスはダイジェストを出力し、統合テストは疑似サービスログと一時 HOME 内のファイルを走査する。これらのテストは実機のログ・ダンプや失敗時の全出力を検査するものではない。 [単体テスト](../tests/test_bridge_unit.py) · [統合テスト](../tests/test_bridge_engine.py)
- エンジンの `share --export` は SSH 経由の `pair` のため意図的に鍵を標準出力に返す。ペアリング先は `~/.config/omarchy/agent-local/remotes/<host>.key` に `0600` で保存する。エンジンの鍵作成処理は Podman secret にも標準入力で渡す。共有解除でコピー済みのホスト鍵が失効することはない。根拠はインストール済み `agent_local.py` の `ensure_key`、`cmd_share`、`cmd_pair`、`remotes_lock`。

## 待ち受けと起動時の認証

`derive_config` は登録モデルのサーバーの host を `127.0.0.1` に置き換え、ポートをエンジンの割り当てから設定する。`cmd_run` も同じ host と port を CLI に指定する。確認した上流 Strata では CLI の host が設定ファイルより優先され、最終的な HTTP サーバーの bind に使われる。元の run config の host は変更しない。インストール済みバイナリでの実際の待ち受けや、run config が起動する別プロセスの待ち受けは未検証。 [ブリッジの実装](../bin/strata-bridge) · [Strata の引数処理](https://github.com/Niko1221/Strata/blob/f60fcb314f0e6e58f0609fbcd1b1e83eb263e800/terminal/serve/server.py#L10029-L10050) · [HTTP サーバー起動](https://github.com/Niko1221/Strata/blob/f60fcb314f0e6e58f0609fbcd1b1e83eb263e800/terminal/serve/server.py#L10468-L10474)

`ExecStartPost` の `wait-ready` は HTTP プロキシ環境を使わずに loopback の `/v1/models` の認証とモデル ID を確認する。無応答は期限まで再試行し、鍵なしで成功した場合などは起動を失敗させる。エンジン経由の初回起動でも認証を確認する。確認の対象は起動時の `/v1/models` に限る。 [ブリッジの実装](../bin/strata-bridge) · [認証テスト](../tests/test_bridge_unit.py)

## Tailscale 経由の公開範囲

インストール済みの omarchy-local-ai 0.22.0 では、`publish_shares` が Tailscale Serve の HTTPS ルート `/local-ai/<rid>` を loopback の共有プロキシへ向ける。`make_share_proxy` は共有 ID とポートを確認して、残りのパスと認証ヘッダーをモデルへ転送する。共通鍵の比較はモデルの使用中判定に使い、転送を許可する条件には使わない。Serve のアクセス制御は tailnet の ACL・grants に従う。別途 Funnel を設定するとインターネットへの公開になり、この構成の前提から外れる。 [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) · [Tailscale Funnel](https://tailscale.com/docs/features/tailscale-funnel)

共有プロキシに `/v1/*` の許可リストはない。参照した Strata の `do_GET` では、静的 UI の `/` と `/web/*`、`/health` と `/api/health` は API キーを要求しない。ヘルス応答にはモデル名、ロード状態、対応機能、鍵の設定有無が含まれる。エンジンも `/local-ai/models.json` をキーなしで配信し、共有モデルの一覧・稼働状態・エラーなどを公開する。静的 UI や稼働情報を見せてもよい相手だけに Serve の到達を許可する運用なら、これらの情報公開は許容できる。推論 API だけの公開、またはモデルの存在や稼働状況も隠す必要がある用途には、現行の共有構成は適さない。実 tailnet での転送は未検証。 [Strata の静的ファイル処理](https://github.com/Niko1221/Strata/blob/f60fcb314f0e6e58f0609fbcd1b1e83eb263e800/terminal/serve/server.py#L7953-L7984) · [UI とヘルス応答](https://github.com/Niko1221/Strata/blob/f60fcb314f0e6e58f0609fbcd1b1e83eb263e800/terminal/serve/server.py#L8214-L8230)

## 入力、ファイル操作、ユーザー権限

- `new_entry` はモデル ID を `strata-` と英小文字・数字・区切り文字に制限し、絶対終端の正規表現で検証する。単独のドット・スラッシュ・改行は新規 ID に入らない。旧レジストリの末尾改行付き ID は同期や実行から除外し、削除時のみ扱う。Strata CLI のプリセット一覧は JSON として読み、文字列名を slug 化して既知のディレクトリにある設定を選ぶ。ユニット名やパスへのモデル名の直接展開はなく、ユニット内のヘルパーパスでは引用符、バックスラッシュ、`%`、`$` を処理する。更新フックのパスは `shlex.quote` で囲う。 [ブリッジの実装](../bin/strata-bridge) · [単体テスト](../tests/test_bridge_unit.py)
- `load_run_config` が見るのは JSON の形などの最低限の条件。実行ファイル、引数、環境、ロード前コマンド、MCP 設定などは Strata に渡る。ファイルの内容は起動時に再読込するため、登録後に第三者が変更できる設定も信頼境界を越える。自動検出を有効にする場合は検出されたプリセットにも同じ信頼が必要。 [ブリッジの実装](../bin/strata-bridge) · [Strata のロード前処理](https://github.com/Niko1221/Strata/blob/f60fcb314f0e6e58f0609fbcd1b1e83eb263e800/terminal/serve/server.py#L5335-L5350)
- ツールチップに入る動的な値は件数のみ。インストール済み Omarchy の `Ui/WidgetButton.qml` のラベルは `Text.PlainText` を使う。右クリックで開くポップアップでは、`Report.safeText` で整形したモデル名、検証済みのポートから組み立てたループバックのエンドポイント、定型文に置き換えた状態を、いずれも `Text.PlainText` で表示する。通知は `Report.safeText` で制御文字やマークアップに使われる文字を除き、長さを制限したうえで引数配列として渡す。モデル名は別途エンジンの manifest に渡る。`tests/test_plugin.py` の `Text.PlainText` の静的検査は `Panel.qml` も対象とする。プラグインの静的テストは Omarchy パネル全体の描画や通知の表示を検証しない。 [ウィジェット](../BarWidget.qml) · [パネル](../Panel.qml) · [サービス](../Service.qml) · [表示用データ処理](../Report.js) · [静的テスト](../tests/test_plugin.py)
- ブリッジは `systemctl --user` を使い、通常の直接の書き込み先はユーザーのホーム配下。ユニット・manifest・フックの既存ファイルは `read_owned` がシンボリックリンクを拒否し、ブリッジの印を照合する。親ディレクトリの参照先や Strata・エンジンの子プロセスまで閉じ込める機構はない。更新フックは実装上 sudo を呼ばない。インストール済み Omarchy の `omarchy-update` はユーザーとしてフックを呼ぶが、その更新処理は sudo の認証を維持するため、フックが呼ぶ実行ファイルと検索パスも信頼する必要がある。
- `Restart=on-failure` は `RestartSec=10s`、10分に3回の起動制限付き。`TimeoutStopSec=60` は停止の待ち時間を設定し、明示的な systemd の stop は再起動を発生させない。エンジン上の `share --off` は公開経路の撤去で、ローカルのモデル停止は `omarchy models stop` が担う。`cmd_share` は共有一覧を先に更新してから Serve に反映するため、失敗後は両者が食い違い得る。プロキシは新規リクエストごとに一覧を確認するが、共有解除時に転送中リクエストを明示的に切断する処理はない。`forget_model` は停止状態を要求し、共有解除に失敗したときに再試行できるよう保留状態を記録する。実機での停止・撤去・転送中の挙動は未検証。 [systemd.service](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html) · [ブリッジの実装](../bin/strata-bridge) · [撤去のテスト](../tests/test_bridge_unit.py)

## サプライチェーン

ブリッジの実行時コードは Python 標準ライブラリを使い、Strata・モデル・コンテナイメージ・リモートコードの取得やバージョン固定を追加しない。登録する manifest の `image` と `files` は空。実際に起動する Strata は `~/.local/bin`、`PATH` または `STRATA_BRIDGE_STRATA` で選ばれ、エンジンにも `PATH` と `STRATA_BRIDGE_ENGINE` による選択がある。プラグイン、実行ファイル、実行環境、上流の更新経路と run config が指す依存物は信頼する。CI の Actions はメジャータグを参照し、`pyflakes` のインストールと Python・Node の版指定も可変なので、CI 自体はコミットや依存バージョンを固定した構成ではない。過去の依存コード・ライセンス・履歴の確認範囲は公開前監査に従う。 [ブリッジの実装](../bin/strata-bridge) · [CI](../.github/workflows/ci.yml) · [公開前監査](publication-audit.md)

## 修正が必要な点

| 重大度 | 根拠と対応 |
| --- | --- |
| 高（信頼できない run config を取り込む場合） | Strata に任意の子プロセスやロード前処理を指定できる設定を引き渡す。取り込み元を信頼できる場合に限ることを登録手順に明記する。信頼できない設定を受け付ける機能には、許可する設定項目と実行権限の見直しが必要。 |
| 中（共有時） | 共有プロキシに API の経路制限がなく、鍵を持たない到達可能な相手にも静的 UI や稼働情報が届き得る。API のみ公開する契約にするなら、プロキシ側で公開する経路・メソッドを制限してテストする必要がある。 |
| 中（鍵の扱い） | 実行時の `STRATA_BRIDGE_SERVE_EXTRA` はテスト用とコメントされているが、本番経路でも CLI 引数末尾に追加される。サービス環境を信頼できても、bind・認証の強制を説明するうえで任意の引数を受け付ける点が残る。テスト用指定を本番の起動経路から外し、鍵の環境継承とクラッシュ時の扱いも確認する。 |

## 検証範囲

レビュー対象はブリッジ `27956ae`、インストール済みの Omarchy 4.6.0 と omarchy-local-ai 0.22.0、上流 Strata `f60fcb314f0e6e58f0609fbcd1b1e83eb263e800` のソース。エンジンの根拠は `/usr/share/omarchy-local-ai/agent_local.py`、Omarchy の根拠は `/usr/share/omarchy` 配下のパッケージソースを参照した。Strata の実行ファイルはこの環境の検索先になかったため、参照した上流ソースと実機で使うバイナリの一致は未確認。

Python のテストは51件中32件成功、19件スキップ。Strata 不在とエンジンが対応 GPU を検出しなかったことがスキップの理由。Node の表示データ処理テストは3件成功。単体テストは一時 HOME と loopback の疑似サーバーを使う。統合テストは実行できる環境でも、systemd・Podman・Tailscale を置き換え、Strata を mock engine で動かす。実サービスの認証と待ち受け、実 journal・クラッシュ時の情報、tailnet の ACL・到達性・共有解除、デスクトップでの表示は未検証。レビューで実物の鍵を読んだり、ネットワーク設定を変更したりしていない。 [テストの環境設定](../tests/support.py) · [統合テスト](../tests/test_bridge_engine.py)
