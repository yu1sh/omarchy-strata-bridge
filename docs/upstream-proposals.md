# Upstream への提案: 下書き

Issue #12。**このファイルは下書きである。upstream への投稿（Issue・コメント・PR）には所有者の承認が必要で、承認があるまで何も投稿しない。** 下書きの英文は upstream へ出す想定で書いてあり、所有者が読んで直してから使う。

確認できたことと確認できなかったことを分けて書く。確認できなかったものを事実としては書かない。

## 確認した環境と範囲

| 対象 | 版・時点 | 備考 |
| --- | --- | --- |
| `omarchy-local-ai`（エンジン） | 0.22.0-1（パッケージ）。`agent_local.py` の SHA-256 先頭 12 桁は `94d9fadcb6a7` | 読み取りのみ。場所は `/usr/bin/omarchy-local-ai` が読み込む `/usr/share/omarchy-local-ai/agent_local.py` |
| `omarchy-local-ai`（upstream） | 最新リリース v0.23.1、`master` は `41eac4a`（2026-12-06 に確認） | 下の「事実確認」で引く関数は、インストール済みの版と `master` で本体が同一だった（関数ごとにソースを比較） |
| Omarchy | 4.6.0-1 | 本体のシェルプラグイン（`/usr/share/omarchy/shell/plugins/`）を読み取りのみ |
| Strata | 未インストール。公開ドキュメントを `main`（`209be8e`）で読んだ。最新リリースは 0.2.28 | 実機の Strata では何も確かめていない |
| Podman | 6.2.1（インストール済み） | 再現は偽の `podman` で行った。`podman rmi ""` だけは、一時 HOME と一時の `XDG_RUNTIME_DIR` を指定して実物でも実行した（#3） |
| Tailscale | 実物は使っていない | 再現はすべて `tests/fakebin` の偽物で行った。Tailscale 自体の挙動は未確認 |
| GPU | この機械には無い（`omarchy-local-ai profile` の `gpus` が空） | 再現用の manifest は `"gpu": "cpu"` にした |

再現は、一時 HOME と `tests/fakebin`（偽の `systemctl`・`tailscale`）を使い、実機の `~/.config` `~/.local/state` と実際の systemd・Tailscale には触れていない。`share` を再現した手順だけは、偽の `systemctl` がエンジンの share プロキシをこの機械の `127.0.0.1:11430` で一時的に起動する。手順の最後で止める。

### 再現の共通準備

リポジトリ直下で実行する。各提案の手順は、この続きに書く。

```sh
repo=$PWD
tmp=$(mktemp -d)
export HOME=$tmp XDG_CONFIG_HOME=$tmp/.config XDG_STATE_HOME=$tmp/.local/state \
       XDG_DATA_HOME=$tmp/.local/share XDG_CACHE_HOME=$tmp/.cache FAKE_SD=$tmp/.fake-sd
state=$HOME/.local/state/omarchy/agent-local
mkdir -p "$tmp/bin" "$FAKE_SD" "$state/models"
# podman は呼ばれた引数を記録するだけの偽物にする（空の引数も見えるように [] で囲む）
cat > "$tmp/bin/podman" <<'SH'
#!/bin/sh
{ printf 'podman'; for a in "$@"; do printf ' [%s]' "$a"; done; echo; } >> "$FAKE_SD/podman.log"
SH
chmod +x "$tmp/bin/podman"
export PATH="$tmp/bin:$repo/tests/fakebin:$PATH"
engine=/usr/bin/omarchy-local-ai

# ブリッジが書くものと同じ形の、画像もファイルも持たない manifest と、そのポート行
mkmodel() { python3 - "$1" "$2" <<'PY'
import json, os, sys
rid, port = sys.argv[1], int(sys.argv[2])
state = os.path.expanduser("~/.local/state/omarchy/agent-local")
manifest = {"schema": 1, "recipe_id": rid, "runtime_id": "strata", "profile": {}, "gpu": "cpu",
            "variant": {"ctx": 8192, "peak_ram_gib": 1.0, "peak_gpu_gib": 0.0},
            "recipe": {"name": rid, "runtime": "strata", "vendor": "local", "kind": "text", "input": ["text"], "server": {"args": []}},
            "runtime": {"api": "openai"}, "image": "", "files": [], "roles": {}, "fileset": ""}
json.dump(manifest, open(f"{state}/models/{rid}.json", "w"), indent=2)
path = f"{state}/ports.json"
ports = json.load(open(path)) if os.path.exists(path) else {}
ports[rid] = port
json.dump(ports, open(path, "w"))
PY
}
```

終わったら `rm -rf "$tmp"` で一時 HOME を消す。

### 重複検索のやり方

読み取りだけを行った。コメント・Issue 作成・リアクションはしていない。検索日は 2026-12-06。

- `gh issue list -R <repo> --state all --search "<語>"` と `gh search issues --repo <repo> --include-prs "<語>"` を、下の語ごとに実行した。
- 検索場所は次の 3 つ。
  - `omacom/omarchy`（Omarchy 本体。Discussions も有効）
  - `omacom/omarchy-local-ai`（エンジンの置き場）
  - `Niko1221/Strata`（Strata の公開リポジトリ。`docs/TERMINAL.md` から確認）
- `gh issue list --search` は広い語だと無関係な Issue が大量に当たる。そのため、語を絞って `gh search issues` で再検索し、当たったタイトルを目で読んだ。`omacom/omarchy` と `Niko1221/Strata` は Issue が数千件あり、全件は読んでいない。見落としがありうる。
- `omacom/omarchy-local-ai` は Issue が 13 件（PR は 196 件）で、Issue は全件のタイトルを読み、PR は語で検索した。
- Discussions は検索していない（`gh` に検索コマンドが無いため）。投稿前に所有者が `omacom/omarchy` の Discussions を一度見るとよい。

## 全体の所見

| # | 提案 | 事実 | 再現 | 重複 | 所見（所有者が決める） |
| --- | --- | --- | --- | --- | --- |
| 1 | 外部ランタイムの manifest を正式に | 確認 | 一部 | 無し（近い #34 あり） | 投稿候補。設計の相談になる |
| 2 | 壊れた manifest を飛ばして報告 | 確認 | 済 | 無し | 投稿候補。小さく明確 |
| 3 | `remove` が画像・ファイルを前提にする | 確認（影響は小さい） | 済 | 無し | 投稿候補。重大度は低い |
| 4 | `share` で key を確かめる | 確認（設計判断） | 済 | 無し | 設計の相談。1 と併せても良い |
| 5 | 自分が作っていない `/local-ai/*` ルートを消さない | 確認 | 済 | 無し（近い #33、#34 あり） | 投稿候補。#33 の変更を見てから |
| 6 | `docs/local-models.md` が無い | **前提が違った** | 不要 | 無し | 取り下げを勧める |
| 7 | プラグインがパネルのカタログに登録 | **前提が弱かった** | 済 | 無し | 取り下げを勧める |
| 8 | Strata 側: run config と環境変数の key | 大半は文書化済み | 未実施 | 近い #5056（解決済み） | 文書の確認 2 点に絞る |

## 1. 外部（コンテナでない）ランタイムを manifest で正式に扱う

### 事実確認

- エンジンの `docs/engine.md` は、`models/<recipe>.json` を「現在の解決済み manifest。存在することがインストール済みを意味する」と書く（状態の表）。項目名は挙げるが、外部が書く場合の必須項目・値の意味・コンテナを使わない場合は書いていない。
- manifest の読み込みは `load_model`（L4243）で、壊れた JSON は `None` を返す。`known_models`（L4252）はファイル名だけで一覧を作る。
- 手書き manifest の必須項目を、項目を 1 つずつ消して `status --json` で実測した。
  - `recipe`・`runtime_id`・`image`・`variant` が無いと `KeyError` で終了コード 1。
  - `gpu`・`fileset`・`files`・`roles`・`runtime` が無くても `status` は通る。
  - これは `model_record`（L4877）が `manifest["recipe"]`・`["runtime_id"]`・`["image"]`・`["variant"]` を直接引くため。文書にある契約ではなく、コードを読んだ結果。
- `start`（`_start`、L5599）は `manifest.get("image")` が空なら画像の取得を飛ばす（L5619）。つまり空の `image` で動くが、これも文書には無い。
- `unchecked` は `engine.md` に 2 か所ある（L121–123、状態の表）。説明は「新しい setup がメモリ不足で起動できなかったとき、`unchecked = true` で保存する。最初の `start` で認証とモデル ID の確認を行う」で、外部が書いてよいとは書いていない。`_start`（L5647）が `unchecked` のときだけ `post_start_checks` を呼ぶ。
- ユニットは Quadlet の `.container` だけをエンジンが作る（`quadlet_path`）。`remove` の `write_unit_files(rid, None)` もそれだけを消す。ブリッジが書く systemd の `.service` は、エンジンから見ると契約の外にある。

### 再現

共通準備のあと。

```sh
mkmodel strata-good 18101
cp "$state/models/strata-good.json" "$tmp/good.json"
for key in recipe runtime_id image variant gpu fileset; do
  python3 - "$key" <<'PY'
import json, os, sys
home = os.environ["HOME"]
manifest = json.load(open(home + "/good.json")); manifest.pop(sys.argv[1], None)
json.dump(manifest, open(home + "/.local/state/omarchy/agent-local/models/strata-good.json", "w"))
PY
  $engine status --json >/dev/null 2>&1; echo "without $key: rc=$?"
done
```

実測した結果は、`recipe`・`runtime_id`・`image`・`variant` を消したときだけ `rc=1`、`gpu`・`fileset` は `rc=0` だった。起動（`start`）と `unchecked` の動きは、GPU とコンテナの無いこの機械では再現していない（再現は未実施。コードを読んだ結果だけ）。

### 重複検索

- 検索語: `external runtime`、`foreign runtime`、`non-container`、`custom runtime`、`third-party runtime`、`manifest`
- `omacom/omarchy-local-ai`: 同種の Issue は**無し**。近いもの: [#34](https://github.com/omacom/omarchy-local-ai/issues/34)（開いている。Omarchy でないヘッドレスなサーバーを、パネルで見て使えるようにする提案。手で足す案と、サーバー側が一覧を公開する案がある。start/stop はしない）。[#17](https://github.com/omacom/omarchy-local-ai/issues/17)（閉じた。DGX OS の機械を Omarchy から設定する提案）。どちらも「同じ機械の非コンテナ・サーバーを start/stop できる manifest」ではない。
- `omacom/omarchy`: 同種の Issue は無し。
- `Niko1221/Strata`: Omarchy 側のエンジン契約に関する Issue は無し。

### Issue 本文の下書き（英語）

> **Title:** Document a manifest contract for runtimes that are not catalog containers
>
> **Context**
> `omarchy models` treats a model as set up when `~/.local/state/omarchy/agent-local/models/<id>.json` exists, and drives it through a user unit named `omarchy-agent-local-model-<id>.service` plus a row in `ports.json`. A third-party plugin can use this to put a model served outside the catalog (for example a local server that is not a container) behind `start`, `stop`, `share`, `pair` and the agents panel. It works today, but only by writing files in a format the docs describe at the level of "a resolved manifest".
>
> **What is not documented (checked against omarchy-local-ai 0.22.0 and master 41eac4a)**
> - Which manifest fields are required. Removing `recipe`, `runtime_id`, `image` or `variant` makes `omarchy models status --json` fail with a `KeyError` in `model_record`; `gpu`, `fileset`, `files`, `roles` and `runtime` are optional in practice.
> - That an empty `image` and empty `files` are valid, and that `start` then skips the image pull.
> - Whether a writer other than the engine may set `unchecked = true`. `docs/engine.md` describes it only for a setup that could not start because memory was busy. `start` runs the post-start authentication check only for such a manifest.
> - That the unit may be a plain `.service` rather than a generated Quadlet `.container`, and that `remove` only deletes the `.container` file.
>
> **Proposal**
> Document these as a small, versioned contract for "external runtime" manifests (required fields, empty `image`/`files`, `unchecked`, ports, unit naming and the hooks the unit must call). If a stricter shape is preferred, a `runtime = "external"` marker would let the engine skip the container-only steps (image pull, `rmi`, file-set removal) explicitly instead of by accident.
>
> **Not proposed**
> Running untrusted code outside the container boundary by default. This is only about naming what a cooperating plugin may write.
>
> Related: #34 (non-Omarchy hosts shown in the panel). That issue is about remote endpoints without start/stop; this one is about a local server the engine should start and stop.

## 2. 壊れた manifest を飛ばして報告する（`status_record`）

### 事実確認

- `status_record`（L5119）は `known_models()` の全部に対し、辞書内包表記 1 つで `model_record(rid, load_model(rid), profile)` を呼ぶ（L5120）。1 つでも例外が出ると全体が落ちる。
- `load_model`（L4243）は壊れた JSON のとき `None` を返し、`model_record`（L4877）は `manifest["recipe"]` を直接引く（L4887）。そのため、壊れた JSON は `TypeError: 'NoneType' object is not subscriptable`、必須項目の欠けた JSON は `KeyError` になる。
- `status_record` は `write_status` の中で呼ばれ、`start`・`stop`・`remove`・`share` の途中と、ユニットのフックの `status --write` でも走る。そのため、1 つの manifest が全モデルの `start`/`stop` を止める。
- インストール済みの版と `master` で、`load_model`・`known_models`・`model_record`・`status_record` の本体は同一。

### 再現

upstream 向けの最小手順。偽物は要らない（`status` は `systemctl --user show` を読むだけ）。

```sh
export HOME=$(mktemp -d); mkdir -p "$HOME/.local/state/omarchy/agent-local/models"
echo '{}' > "$HOME/.local/state/omarchy/agent-local/models/broken.json"
omarchy-local-ai status --json      # KeyError: 'recipe'、終了コード 1
```

共通準備を使った手順で、正常なモデルが 1 つあるときも確認した。

```sh
mkmodel strata-good 18101
echo '{"recipe_id": "strata-bad"}' > "$state/models/strata-bad.json"
$engine status --json   # KeyError: 'recipe'（rc=1）。正常な strata-good も一覧に出ない
echo '{not json' > "$state/models/strata-bad.json"
$engine status --json   # TypeError: 'NoneType' ...（rc=1）
$engine start strata-good   # 同じ TypeError（rc=1）。正常なモデルの start も止まる
rm "$state/models/strata-bad.json"; $engine status --json   # 直る
```

### 重複検索

- 検索語: `status_record`、`malformed manifest`、`corrupt manifest`、`KeyError`、`status --json traceback`
- `omacom/omarchy-local-ai`: **無し**（Issue 13 件を全件読んだ）。
- `omacom/omarchy`: **無し**（`status_record` は 0 件。`malformed manifest` に当たったのはプラグインの manifest の話で別件）。
- `Niko1221/Strata`: 無関係なもののみ。

### Issue 本文の下書き（英語）

> **Title:** One unreadable or incomplete model manifest makes `omarchy models status` fail for every model
>
> **What happens**
> `status_record` builds every model's row in one comprehension (`model_record(rid, load_model(rid), profile)`). `load_model` returns `None` for a file that is not valid JSON, and `model_record` indexes `manifest["recipe"]` directly, so a single bad file raises and the whole command exits 1. Because `write_status` calls it, `start`, `stop`, `share`, `remove` and the unit hooks (`status --write`) fail for the healthy models too.
>
> **Reproduce** (omarchy-local-ai 0.22.0; the same code is on master 41eac4a)
> ```sh
> export HOME=$(mktemp -d); mkdir -p "$HOME/.local/state/omarchy/agent-local/models"
> echo '{}' > "$HOME/.local/state/omarchy/agent-local/models/broken.json"
> omarchy-local-ai status --json   # KeyError: 'recipe' (exit 1)
> echo '{not json' > "$HOME/.local/state/omarchy/agent-local/models/broken.json"
> omarchy-local-ai status --json   # TypeError: 'NoneType' object is not subscriptable (exit 1)
> ```
> With one valid manifest next to it, the valid model is also missing from the output and `start <valid>` fails with the same traceback.
>
> **Expected**
> Skip the model whose manifest cannot be read or lacks required fields, keep listing the others, and report the skipped one, for example as a row with `error` set or an entry in a `skipped` list in `status.json`, so the panel can show why.
>
> **Why it matters**
> Anything that writes a manifest by hand (a plugin, an interrupted write on a full disk, an edit) can stop every local model. The engine writes with an atomic replace, so this is rare for its own files; the risk comes from other writers.

## 3. `remove` が画像とファイルを前提にする

### 事実確認

`_remove_files`（L5930）の 2 点。

- L5944: `shutil.rmtree(os.path.join(data_dir(), "models", rid), ignore_errors=True)` を、manifest の `files` が空かどうかに関係なく実行する。manifest が `files: []` なら、そこに消すものは無いはずだが、同名のディレクトリがあれば消える。
- L5941・L5969: `removed_images = {manifest["image"]}` に空文字を入れ、他のモデルが同じ空の画像を持たないときは `podman rmi ""` を呼ぶ。戻り値が 0 のときだけ数える作りになっている。
- 実物の Podman 6.2.1 で、一時 HOME と一時の `XDG_RUNTIME_DIR` を指定して `podman rmi ""` を実行すると、`Error: parsing reference "": repository name must have at least one component`、終了コード 125 になった。エンジンは戻り値が 0 のときだけ数えるので、画面には出ない。
- 影響の見込み: `rmtree` が実害になるのは、`strata-<id>` と同名のディレクトリを他の道具が `data_dir()/models/` に作った場合に限り、ブリッジは作らない。`rmi ""` は無視されるエラーを 1 回出すだけの雑音。どちらも重大度は低い。
- インストール済みの版と `master` で、`_remove_files` と `cmd_remove` の本体は同一。

### 再現

共通準備のあと。

```sh
mkmodel strata-good 18101
d=$XDG_DATA_HOME/omarchy/agent-local
mkdir -p "$d/models/strata-good"; echo keep > "$d/models/strata-good/sentinel.txt"
$engine remove strata-good     # 「... 1 image(s)」と表示される（偽 podman は成功を返すため）
test -e "$d/models/strata-good/sentinel.txt" && echo remains || echo deleted   # deleted
cat "$FAKE_SD/podman.log"      # podman [rmi] []   ← 空の引数で呼ばれている
# 画像が空のモデルが 2 つあると rmi は呼ばれない（残る側が同じ空の画像を持つため）
rm -f "$FAKE_SD/podman.log"; mkmodel strata-a 18102; mkmodel strata-b 18103
$engine remove strata-a; grep rmi "$FAKE_SD/podman.log" || echo "(no rmi)"   # (no rmi)
```

実測で、`sentinel.txt` は消え、`podman [rmi] []` が記録された。2 つあるときは `rmi` が呼ばれなかった。

### 重複検索

- 検索語: `remove podman rmi`、`podman rmi`、`remove rmtree`、`remove manifest files`、`remove image`、`omarchy models remove`
- `omacom/omarchy-local-ai`: **無し**。
- `omacom/omarchy`: **無し**（`omarchy models remove` で当たったのは、パネルから管理するようにした既存の PR [#19829](https://github.com/omacom/omarchy/pull/19829) のみで別件）。
- `Niko1221/Strata`: **無し**。

### Issue 本文の下書き（英語）

> **Title:** `remove` runs container-only cleanup for a manifest that has no image and no files
>
> **What happens** (omarchy-local-ai 0.22.0, same code on master 41eac4a)
> For a manifest with `"image": ""` and `"files": []`, `_remove_files`:
> 1. deletes `<data_dir>/models/<recipe>` unconditionally (`shutil.rmtree(..., ignore_errors=True)`), and
> 2. adds `manifest["image"]` (the empty string) to the images to remove and, when no other model keeps the same empty image, runs `podman rmi ""`.
>
> **Reproduce**
> With a temporary `HOME`, a manifest for `foo` with an empty image and no files, a stub `podman` that logs its arguments, and a directory `<data_dir>/models/foo/sentinel.txt`: `omarchy-local-ai remove foo` deletes the sentinel and the stub logs `podman rmi ""`.
>
> **Impact**
> Low. The directory only matters if something else created it; `podman rmi ""` fails with exit 125 (`repository name must have at least one component`, Podman 6.2.1) and the engine ignores it. It is still surprising for a manifest that, by its own fields, has nothing in either place.
>
> **Suggestion**
> Skip the file-set removal when `files` is empty and skip `rmi` when `image` is empty. This also fits a documented contract for manifests the engine did not set up (see the separate issue about external runtimes).

## 4. `share` で「key が要る」ことをエンジンが確かめる

### 事実確認

- エンジンは、モデルが key を要求するかどうかを `post_start_checks`（L3108）で確かめる。key 無しの要求が 401 か 403 でなければ拒否する。呼ばれるのは、`activate` の中（L4465。モデルを新しく setup して起動するとき）と、`unchecked` が付いた manifest の最初の `start`（L5647）だけ。
- `cmd_share`（L6466）は、manifest があることと tailnet 名があることしか確かめず、モデルの key を確かめない。`share` が作るルートの転送先 `share-proxy` は、設計コメント（L6516 付近）のとおり「key の確認を含め、要求をそのまま転送する」。確認はモデルのサーバーに任せている。
- よって、`unchecked` を持たない手書き manifest のモデルを、key を要求しないサーバーのまま `share` できる。
- インストール済みの版と `master` で、`post_start_checks`・`_start`・`cmd_share`・`make_share_proxy` の本体は同一。
- これは不具合というより設計の選択で、エンジンの意図は「モデルのサーバーが key を拒否する」ことに寄せてある。

### 再現

共通準備のあと。key を要求しない小さな HTTP サーバーを、`127.0.0.1:18101` に立てて使う。

```sh
mkmodel strata-good 18101
python3 - <<'PY' &
import http.server, json
class H(http.server.BaseHTTPRequestHandler):
  def do_GET(self):
    body = json.dumps({"data": [{"id": "strata-good"}]}).encode()
    self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
  def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", 18101), H).serve_forever()
PY
stub=$!; sleep 1
$engine share strata-good      # rc=0。https://<偽のホスト名>/local-ai/strata-good/v1 を公開した、と表示される
sleep 1
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:11430/strata-good/v1/models   # 200（key 無し）
$engine share strata-good --off; systemctl --user stop omarchy-agent-local-share.service; kill $stub
```

実測で、`share` は終了コード 0 で成功し、share プロキシ越しの key 無しの要求が 200 を返した。これはエンジンのプロキシまでの結果で、Tailscale を通した経路は確かめていない（偽の `tailscale` を使った）。

### 重複検索

- 検索語: `share key`、`share proxy key`、`share without key`、`unauthenticated`、`omarchy models share`
- `omacom/omarchy-local-ai`: **無し**。近いもの: [#33](https://github.com/omacom/omarchy-local-ai/pull/33)（開いている PR。tailnet に加えて Circle でも共有する。`share` の公開経路が変わる可能性があり、投稿前に中身を確認する。**本文は未読**）。
- `omacom/omarchy`: **無し**。近いもの: [PR #20842](https://github.com/omacom/omarchy/pull/20842)（開いている。未セットアップのモデルで `share` したとき、SSH サーバーを先に設定してしまうのを防ぐ。key の確認とは別件）。
- `Niko1221/Strata`: **無し**。

### Issue 本文の下書き（英語）

> **Title:** `omarchy models share` does not check that the model enforces its key
>
> **Observation** (omarchy-local-ai 0.22.0, same code on master 41eac4a)
> The "server must refuse a request without the key" check (`post_start_checks`) runs when a recipe is set up with `use`, and on the first `start` of a manifest flagged `unchecked`. `omarchy models share <id>` only checks that the manifest exists and that the machine has a tailnet name, then publishes `/local-ai/<id>`. The share proxy forwards requests untouched, so key enforcement is left entirely to the model server.
>
> **Reproduce**
> Temporary `HOME`, a hand-written manifest and port row for `foo`, stub `systemctl`/`tailscale`, and a local HTTP server on that port that answers `200` to `GET /v1/models` without any key. `omarchy-local-ai share foo` succeeds, and `GET /foo/v1/models` through the share proxy (port 11430) returns `200` with no `Authorization` header.
>
> **Why it might matter**
> A model whose server does not enforce the key becomes reachable by every peer allowed on the tailnet. For catalog recipes the start-time check makes this unlikely; for a model set up some other way, `share` is the last point where the engine could notice.
>
> **Suggestion**
> Before publishing, probe the model's loopback endpoint once without a key and refuse to share (with the same message as `post_start_checks`) unless it answers 401/403. If you prefer to keep this at start time only, documenting that sharing assumes a checked model would also help.
>
> I realise forwarding "untouched, key check included" is deliberate; this is a request to add a cheap guard, not to change the proxy.

## 5. 自分が作っていない `/local-ai/*` の serve ルートを消さない

### 事実確認

- `serve_handlers`（L6151）は、Tailscale Serve の設定のうち `/local-ai` と `/local-ai/` 以下のルートを集める。
- `publish_shares`（L6230）は、自分が作る `want` に無いルートを `/local-ai/models.json` 以外すべて `serve_off` で消す（L6253–6255）。作ったのが誰かは見ていない。
- そのため、別の公開者（たとえば #34 が提案する非 Omarchy ホスト用の公開物）が `/local-ai/<x>` を作っても、エンジンが次にルートを公開し直す（`share` と、`publish=True` の `write_status`）ときに消される。実測は `share` だけで行った。`/local-ai` の外のルート（たとえば `/other`）は残る。
- インストール済みの版と `master` で、`serve_handlers` と `publish_shares` の本体は同一。

### 再現

共通準備のあと。偽の `tailscale` の設定ファイルに、自分以外のルートを 2 つ置いてから `share` を実行する。

```sh
mkmodel strata-good 18101
python3 - <<'PY'
import json, os
json.dump({"Web": {"testhost.tail1234.ts.net:443": {"Handlers": {
  "/local-ai/other": {"Proxy": "http://127.0.0.1:9999"},
  "/other": {"Proxy": "http://127.0.0.1:9998"}}}}}, open(os.environ["FAKE_SD"] + "/serve.json", "w"))
PY
$engine share strata-good
python3 -c "import json,os;print(sorted(json.load(open(os.environ['FAKE_SD']+'/serve.json'))['Web']['testhost.tail1234.ts.net:443']['Handlers']))"
# ['/local-ai/models.json', '/local-ai/strata-good', '/other']   ← /local-ai/other だけ消えた
$engine share strata-good --off; systemctl --user stop omarchy-agent-local-share.service
```

実測で、`/local-ai/other` は消え、`/other` は残った。これはエンジンが `serve_off` を呼んだ結果で、実物の Tailscale で同じ挙動になるかは確かめていない。

### 重複検索

- 検索語: `tailscale serve`、`serve routes`、`serve off`、`/local-ai`、`models.json`
- `omacom/omarchy-local-ai`: **無し**。近いもの: [#34](https://github.com/omacom/omarchy-local-ai/issues/34)（別の公開者が同じ `/local-ai/models.json` を `tailscale serve` で公開する案を含む）。[#33](https://github.com/omacom/omarchy-local-ai/pull/33)（開いている。Circle 共有。経路が変わるので投稿前に確認）。
- `omacom/omarchy`: **無し**。近いもの: #18733（<https://github.com/omacom/omarchy/issues/18733>。Circle 共有。開いている。Issue か PR かは未確認）。
- `Niko1221/Strata`: **無し**。

### Issue 本文の下書き（英語）

> **Title:** `publish_shares` removes `/local-ai/*` Tailscale Serve routes it did not create
>
> **What happens** (omarchy-local-ai 0.22.0, same code on master 41eac4a)
> `publish_shares` reads the current Serve handlers under `/local-ai` and calls `serve_off` for every one that is not in its own `want` set (other than `/local-ai/models.json`). It does not check who created a route. A separate publisher that registers `/local-ai/<something>` loses it the next time the engine refreshes status or `share` runs. Routes outside `/local-ai` are untouched.
>
> **Reproduce**
> Temporary `HOME`, stub `tailscale` whose `serve status --json` already contains `/local-ai/other` and `/other`, one manifest and `omarchy-local-ai share foo`. Afterwards `/local-ai/other` is gone; `/other` remains.
>
> **Why it matters**
> #34 sketches a publisher for hosts that do not run Omarchy and serves the same `/local-ai/models.json` shape. Plugins that register models with the engine may also want to publish additional routes. The cleanup makes coexistence impossible.
>
> **Suggestion**
> Only remove routes the engine knows it created, for example those whose target is `http://127.0.0.1:<SHARE_PROXY_PORT>/<id>` or ones recorded in `shared.json`. Alternatively, reserve a prefix for third parties (for example `/local-ai/ext/`) and leave it alone.
>
> Related: #33 changes how sharing is published; this should be rechecked against it.

## 6. `docs/local-models.md` がパッケージに無い

### 事実確認

- インストール済みの Omarchy 4.6.0-1 の `shell/plugins/local-models/README.md` が、`[docs/local-models.md](../../../docs/local-models.md)` を指す。この相対パスは `/usr/share/omarchy/docs/local-models.md` に解決され、そのファイルは**存在しない**。パッケージのファイル一覧にも `docs/` は無い。
- ただし、upstream のリポジトリには `docs/local-models.md`（26 行）が**ある**。`omacom/omarchy` の v4.6.0 タグにも `quattro` ブランチにもある。GitHub 上で README のリンクは開ける。
- よって、「文書が存在しない」という元の前提は事実と違った。実際に起きているのは「パッケージ版の README の相対リンクが切れる」ことだけで、文書はパッケージに同梱されていない。

### 再現

不要（ファイルの有無の確認のみ）。`ls /usr/share/omarchy/docs` が失敗し、`gh api repos/omacom/omarchy/contents/docs/local-models.md?ref=v4.6.0` が成功することで確かめた。

### 重複検索

- 検索語: `local-models.md`、`docs local-models`、`engine.md`
- どのリポジトリにも、パッケージ同梱を求める Issue は**無し**。

### 所見と Issue 本文の下書き（英語）

所有者への提案: **取り下げる**。パッケージ版の README のリンクが切れるだけで、文書は upstream にあり、ブリッジの回避策にも関係しない。出すなら、投稿の手間に見合わない軽い Issue になる。

> **Title:** The packaged local-models plugin README links to `docs/local-models.md`, which is not installed
>
> `/usr/share/omarchy/shell/plugins/local-models/README.md` (omarchy 4.6.0-1) links to `../../../docs/local-models.md`. In the package that resolves to `/usr/share/omarchy/docs/local-models.md`, which does not exist (the package ships no `docs/`). The file exists in the repository (`docs/local-models.md` at v4.6.0), so the link only works on GitHub. Either ship the doc, or link the README to its GitHub URL.

## 7. プラグインがパネルのカタログにモデルを登録する

### 事実確認

- エンジンのカタログは、エンジン自身のディレクトリか `OMARCHY_LOCAL_AI_CATALOG` が指す 1 つのディレクトリからだけ読む（`load_catalog`、L1486）。プラグインがレシピを足す口は無い。`list.json`（パネルの「+」の提案）は、そのカタログの `recipe_listing`（L1688）だけから作られる。
- 一方、**セットアップ済みのモデルはパネルに出る**。インストール済みの `shell/plugins/agents/Main.qml` の `localModelAdded` が、この機械のモデル（`host === ""`）を自動で並べる。これは [omacom/omarchy#20192](https://github.com/omacom/omarchy/pull/20192)（マージ済み）で入った。
- ブリッジのモデルは manifest を書いた時点でセットアップ済みなので、すでにパネルに出る。足りないのは「未セットアップのレシピとして『+』に出す」口だけで、ブリッジはそれを要らない。
- 元の Issue の括弧書き（「実行中・登録済みのモデルだけが出る」）は、`status.json` 側では正しいが、ブリッジにとって不便な点ではなかった。

### 再現

共通準備のあと。

```sh
mkmodel strata-good 18101
$engine list --json | python3 -c "import json,sys;r=json.load(sys.stdin);print(len(r),[x['id'] for x in r if 'strata' in x['id']])"   # 23 []
$engine status --write; python3 -c "import json,os;print(list(json.load(open(os.environ['HOME']+'/.local/state/omarchy/agent-local/status.json'))['models']))"   # ['strata-good']
```

実測で、`list.json`（カタログ）には出ず、`status.json`（セットアップ済み）には出た。パネルの描画そのものは確かめていない（読み取りのみで、実機のパネルを操作していない）。

### 重複検索

- 検索語: `catalog plugin`、`register model panel`、`custom recipe`、`third-party recipe`、`recipe plugin`
- `omacom/omarchy-local-ai`: 同種は**無し**（関連語で当たったのは #34 のみ）。
- `omacom/omarchy`: 同種は**無し**。近いもの: [PR #20192](https://github.com/omacom/omarchy/pull/20192)（マージ済み。上の `localModelAdded`）、[PR #8694](https://github.com/omacom/omarchy/pull/8694)（閉じた。コミュニティの Local AI プラグインを文書化する案）。
- `Niko1221/Strata`: 無関係なもののみ。

### 所見と Issue 本文の下書き（英語）

所有者への提案: **取り下げる**。ブリッジには不要で、必要になった時点で #1 の契約に含められる。出すなら、次のように弱い要望になる。

> **Title:** Let a plugin contribute recipes to the "+" offers in the agents panel
>
> The engine reads recipes only from its own catalog directory (or `OMARCHY_LOCAL_AI_CATALOG`), and `list.json` is built from that catalog alone. A plugin can make a model appear as set up by writing a manifest (it shows in the panel since #20192), but it cannot offer a not-yet-set-up model in the "+" list. If that is wanted, an extra catalog directory list, or a documented `list.json` merge point, would do.

## 8. Strata 側: run config の取得と、環境変数から key を渡す方法

### 事実確認

Strata は未インストールで、公開ドキュメント（`main`、`209be8e`、最新リリース 0.2.28）だけを読んだ。実機の Strata では何も確かめていない。

- 環境変数の key は**文書化されている**。`docs/DETAILS.md` に「`STRATA_API_KEY` sets one too」（複数 key の説明の一文）がある。ブリッジはこれを使い、派生した run config から `api_key` と `api_keys` を取り除いている。
- launch の run config の場所は、`docs/TERMINAL_LAUNCH.md` が「`launch/<name>.json` in the state folder」と書く。ブリッジは Linux の `~/.local/state/strata/launch/<slug>.json` を読んでいるが、このパス自体は文書では確認できなかった（Strata のドキュメントとコードで `state/strata/launch` を検索して当たらなかった）。
- run config を機械可読に列挙する口として、`strata models list --installed --output json`（`docs/TERMINAL.md`）がある。ブリッジは `strata launch --list-presets --output json` を使う。後者の出力の各項目に run config のパスが含まれるかは、文書から確認できなかった。
- `STRATA_API_KEY` が run config の `api_key` より優先されるかは、文書では確認できなかった。Strata の [#5056](https://github.com/Niko1221/Strata/issues/5056)（閉じた）は「`STRATA_API_KEY` を設定していると、`strata launch --retune` が生成した key を環境変数が上書きして 401 になる」と報告しており、少なくとも tuning の経路では環境変数が優先される。サーバー起動の経路の優先順位は未確認（`docs/publication-audit.md` にも同じ未確認が残っている）。

したがって、元の Issue の「機械可読な『環境変数の key で起動する』選択肢」は、すでに `STRATA_API_KEY` で足りる可能性が高い。残るのは次の 2 点の確認で、**Strata の実機での確認は未実施**。

1. `strata launch` のプリセットから run config のパスを、文書化された安定した方法で得られるか。
2. run config に `api_key` があって `STRATA_API_KEY` も設定されているとき、`strata serve` はどちらを使うか。

### 再現

未実施。Strata が未インストールで、実機に入れる操作はこの Issue の範囲外のため。

### 重複検索

- 検索語: `STRATA_API_KEY`、`api_key precedence`、`list-presets`、`launch preset`、`run config`、`profile serve`、`api_key`
- `Niko1221/Strata`: 同種の Issue は**無し**。近いもの: [#5056](https://github.com/Niko1221/Strata/issues/5056)（閉じた。上記）。[#6388](https://github.com/Niko1221/Strata/issues/6388)（開いている。Docker で `STRATA_SET` から外した key が保存済みプリセットに残る。key が設定ファイルに残る話で、方向は近いが別件）。[#7507](https://github.com/Niko1221/Strata/issues/7507)・[#7533](https://github.com/Niko1221/Strata/issues/7533)（閉じた。`--list-presets` の表示の修正で別件）。
- `omacom/omarchy`・`omacom/omarchy-local-ai`: `STRATA_API_KEY` を含め、**無し**。

### Issue 本文の下書き（英語）

> **Title:** Document where a launch preset's run config lives, and which key wins when both the run config and `STRATA_API_KEY` set one
>
> I integrate Strata with another tool that starts `strata serve --profile <run config>` itself and wants the API key to come only from the environment, so no file or argument holds it. Two things I could not confirm from the docs (checked against `docs/DETAILS.md`, `docs/TERMINAL.md` and `docs/TERMINAL_LAUNCH.md` on `main`):
>
> 1. **Where is a preset's run config?** `docs/TERMINAL_LAUNCH.md` says `launch/<name>.json` in the state folder. Is `${XDG_STATE_HOME:-~/.local/state}/strata/launch/<slug>.json` on Linux stable, and how is `<slug>` derived from the preset name? Could `strata launch --list-presets --output json` include the run config path for each preset, so a tool does not have to rebuild it?
> 2. **Precedence.** `docs/DETAILS.md` says `STRATA_API_KEY` sets a key. If the run config also has `api_key` or `api_keys`, which does `strata serve --profile` use, or are they merged? #5056 shows the environment variable overriding a generated key during tuning; I could not find the rule for `serve`.
>
> A sentence in the docs for each would let such integrations drop their own workaround (today I remove `api_key`/`api_keys` from a copy of the run config and set `STRATA_API_KEY`).

## 投稿の前に

- すべての投稿に所有者の承認が要る。このファイルの英文は下書きで、承認の前に直してよい。
- 検索は 2026-12-06 時点。投稿の直前に、近い Issue/PR（特に #33、#34、omarchy の #18733、#20842）を読み直す。#33 の本文は読んでいない。
- 投稿の順序の目安は、#2（小さく明確）→ #3 → #5 → #1（設計の相談）。#4 は #1 の中に含めるか別にするかを所有者が決める。#6・#7 は取り下げを勧める。#8 は Strata の実機で 2 点を確かめてから、または確かめずに「文書の確認」として出す。
- 下書きには実機のホスト名・ユーザー名・tailnet 名・鍵を入れていない。再現に出てくる `testhost.tail1234.ts.net` は `tests/fakebin/tailscale` の偽の名前である。
