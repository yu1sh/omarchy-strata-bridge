# Strata Bridge

Makes a model served by Strata usable with `omarchy models`: the same
`start`, `stop`, `share`, `pair` and `status` that work for the models Omarchy installs itself, and
the agents panel (`omarchy agent --local-model <id>`).

This plugin is for Omarchy users who already run Strata models and want to use them with
Omarchy's agent tools on the same machine or from another machine on their tailnet.

## Not affiliated

Strata Bridge is an independent plugin. Omarchy, Strata, and Tailscale do not publish or
endorse it. Their names and trademarks belong to their respective owners.

## How it works

The bridge registers models with the packaged engine and runs Strata on IPv4 loopback.
The [architecture guide](docs/how-it-works.md) explains the files the engine reads, how
sharing and pairing work, and where the API key is stored.

## What is in the folder

- `bin/strata-bridge` - the helper (python3, standard library only).
- `Service.qml` - runs `strata-bridge sync` a few seconds after the shell starts.
- `BarWidget.qml` - an optional bar indicator with counts in the tooltip. Left-click to sync or right-click to open the model list.
- `Panel.qml` - the model list popup, showing model names, endpoints, and status.
- `Report.js`, `i18n/en.json`, `i18n/ja.json` - helpers and strings for the QML.
- `tests/` - the test suite (see "Tests").

## Host requirements

| Component | Requirement |
| --- | --- |
| Omarchy | Model host and pairing client. The host needs Python 3.8+ and a systemd user session. See [Compatibility](#compatibility). |
| Packaged `omarchy-local-ai` engine | Model host and pairing client. See [Compatibility](#compatibility). |
| Strata | CLI on the model host, a trusted run config or launch preset, and a model that fits available memory. See [Compatibility](#compatibility). |
| Tailscale | Both machines must have tailnet access. Tailscale Serve must be enabled for the model host. |
| `sshd` | The pairing client must be able to log in to the host account that shared the model. |
| Podman | The packaged engine uses it for secret management on the model host. |

## Quick start

### 1. Install and enable

On Omarchy 4.6.0, install and enable the plugin from GitHub:

    omarchy plugin add https://github.com/yu1sh/omarchy-strata-bridge --enable --yes

Omarchy uses the manifest ID as the checkout directory name:
`~/.config/omarchy/plugins/yu1sh.strata-bridge/`. Install the post-update hook from that checkout:

    "$HOME/.config/omarchy/plugins/yu1sh.strata-bridge/bin/strata-bridge" install-hook

The hook at `~/.config/omarchy/hooks/post-update.d/50-strata-bridge` runs `strata-bridge sync --quiet`
after `omarchy update`. You can configure the optional bar widget in the shell's plugin settings.

For the short `strata-bridge` commands below, link the helper into `~/.local/bin` if that directory is
on your `PATH`. If you already made the link, keep it if it points to the checkout above. If it
points to an old checkout or is dangling, remove that symlink before recreating it:

    mkdir -p "$HOME/.local/bin"
    ln -s "$HOME/.config/omarchy/plugins/yu1sh.strata-bridge/bin/strata-bridge" "$HOME/.local/bin/strata-bridge"

You can also run the helper by its full path.

![Strata Bridge widget preview in Tokyo Night with warnings](docs/images/widget-preview.png)

Right-click the bar widget to open the [read-only Strata dashboard](docs/dashboard.md).

### 2. Add and start a model

    strata-bridge add /path/to/strata-run-config.json
    omarchy models start strata-id

Replace `strata-id` with the registered model ID shown by `strata-bridge list`. See
[Register models](#register-models) for presets and other options.

### 3. Share and pair

On the model host:

    omarchy models share strata-id

On the other Omarchy machine, replace `host` with the model host's Tailscale name:

    omarchy models pair host
    omarchy agent --local-model host/strata-id

If the host uses a different login name, run `omarchy models pair user@host`. Use the short host
name shown by pairing and the same model ID in the share and agent commands.

## Network exposure

Sharing uses Tailscale Serve and is limited to peers allowed by the tailnet's access rules.
The bridge does not use Funnel or publish models to the internet. Keep Funnel off for the
shared listener. The proxy also forwards Strata's UI (`/` and `/web/*`) and health endpoints
(`/health` and `/api/health`), which do not require the API key. The engine's
`/local-ai/models.json` also exposes share and status information without the key.
Allow access only to peers you trust with that information. See the
[threat model](docs/threat-model.md#tailscale-経由の公開範囲).

Pairing uses OpenSSH separately from Serve. Omarchy's SSH setup can open TCP port 22 in
UFW. Check which interfaces and networks can reach the SSH port and keep it off the
public internet. See [Security](SECURITY.md) for reporting security issues.

## How this differs

- `omarchy-strata-control` provides its own bar controls and lifecycle for Strata.
  Strata Bridge integrates models with Omarchy's packaged engine. They can be installed
  side by side in principle. Starting the same model twice can contend for ports and GPU memory.
- `0xSero/omarchy-local-ai` manages Docker deployments and its own tailnet shares. It can
  be installed alongside the bridge in principle if the bridge and Omarchy keep using the
  packaged engine. Watch for a CLI name conflict and overlap in GPU use, ports, or Serve routes.

Live coexistence remains unverified. See the [interoperability review](docs/interop.md).

## Update

    omarchy plugin update yu1sh.strata-bridge --yes

This fast-forwards the Git checkout in place, so the path used by the hook and generated systemd
units stays valid.

## Register models

Register only Strata run configs and presets you trust. A config can direct Strata to run
commands under your account. See the [high-risk finding in the threat model](docs/threat-model.md#修正が必要な点).

From a Strata run config (the JSON `strata serve --profile` takes):

    strata-bridge add /path/to/strata-run-config.json

or from a `strata launch` preset:

    strata-bridge add --preset <preset-name>

Options: `--id` (default `strata-<model name>`), `--name` (label in the panel), `--peak-gpu-gib` and
`--peak-ram-gib` (what the engine's start check compares to free memory; by default a conservative
guess that is replaced by the measured value after the first real start).

Adding the same config again is a fresh start (edits are taken up). `strata-bridge list` shows what is
registered and which launched presets could be; `strata-bridge status` says whether each model is
complete; `strata-bridge discover on` registers launched presets automatically at every sync (off by
default). `strata-bridge forget <id>` removes one model's unit, manifest and port row.

The bridge looks for `omarchy-local-ai` on `PATH`, then in `/usr/bin`, and for `strata` in
`~/.local/bin`, then on `PATH`. Set `STRATA_BRIDGE_ENGINE` or `STRATA_BRIDGE_STRATA` to an absolute
executable path to override lookup. These variables select the executable only. The bridge
builds the `strata serve` arguments without appending arguments from the environment.

Then use it like any other model:

    omarchy models start strata-<id>
    omarchy models share strata-<id>      # publish it over Tailscale
    omarchy models stop strata-<id>

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Share is unreachable | On the model host, run `tailscale serve status` and check for the HTTPS route under `/local-ai/strata-id`. If the route is present, check that the client can reach the host and that tailnet access rules allow it. |
| Serve is not enabled | If `omarchy models share strata-id` reports `tailscale serve didn't answer`, check that Tailscale is running. Ask a tailnet admin to enable HTTPS certificates for Serve. If the Tailscale CLI presents a consent URL, have the admin follow it to enable the missing requirements. Retry the share and check `tailscale serve status`. [Tailscale Serve setup](https://tailscale.com/docs/features/tailscale-serve#get-started-with-serve) |
| New model is marked `unchecked` | The first successful `omarchy models start strata-id` checks API authentication and clears the flag in the manifest. |
| Shared model is missing on the client | Only running shared models appear in the peer's agent model list. Check `omarchy models status` on the host and start the model if it is stopped. |
| Agent auto-compaction fails at the token cap | The Issue #8 report describes a paired session with Strata thinking effort set to `high` that failed with `Summarization failed: generation hit the token cap and the summary is incomplete`. The report attributes the incomplete summary to a 16,384-token request cap, with 12,288 tokens reserved for thinking and about 4,096 left for the answer. The Strata settings and token counts have not been independently verified. [Issue #8](https://github.com/yu1sh/omarchy-strata-bridge/issues/8) |
| Pair fails over SSH | Check `ssh user@host` from the client. On `Permission denied (publickey)`, verify the host account and its authorized SSH key. If the connection is refused, check that the host's SSH server is running. |
| Start is refused for insufficient VRAM | Stop another model using the GPU if you can, then retry. Before the first successful start, the engine uses the configured or estimated peak memory. |
| Model is shared but unavailable | Run `omarchy models status` on the host and start the model if it is stopped. If it fails to start, check `journalctl --user -u omarchy-agent-local-model-strata-id.service` on the host. |

Replace `host` and `strata-id` with your host name and model ID.

## How the API key is handled

- The key is the engine's own: `~/.config/omarchy/agent-local/key` (created, mode 0600, by
  strata-bridge only if the engine has not made it yet).
- strata-bridge never prints or logs it, and never writes it into a manifest, a unit, a run config or
  the registry.
- The unit's `ExecStart` is `strata-bridge run <id>`, which reads the key file and hands it to
  `strata serve` as the environment variable `STRATA_API_KEY`, then `exec`s. Treat the process
  environment as sensitive.
- The run config Strata serves is a derived copy under
  `~/.local/state/omarchy/strata-bridge/configs/<id>.json` (mode 0600) with host `127.0.0.1`, the
  port from `ports.json`, the model id added to `aliases` (`model_name` is kept, because Strata looks
  up per-model settings by it; a config without `model_name` gets the model id as its `model_name`),
  and any `api_key`/`api_keys` removed. Your source run config is never edited.
- After every start `strata-bridge wait-ready` checks the server: 401/403 without the key, 200 with
  it, and the model ID listed in `/v1/models`. Failure of this check fails the unit's start. The
  engine repeats its own pre-use check on the first start (`unchecked` in the manifest).

## Uninstall

Stop any running Strata models registered with the bridge using `omarchy models stop strata-<id>`.
Clean up the bridge before removing its checkout:

    "$HOME/.config/omarchy/plugins/yu1sh.strata-bridge/bin/strata-bridge" uninstall --yes &&
        omarchy plugin remove yu1sh.strata-bridge --yes

The bridge uninstaller removes the hook
`~/.config/omarchy/hooks/post-update.d/50-strata-bridge`; every unit
`omarchy-agent-local-model-strata-*.service` it wrote (only files carrying its marker line); every
manifest `strata-*.json` it wrote and the matching rows in `ports.json`; shares of those models; and
its registry and registered models' derived configs under `~/.local/state/omarchy/strata-bridge/`.
The lock file stays available to concurrent bridge commands. Strata's source configs and model files
are kept. If you created the `~/.local/bin/strata-bridge` symlink, manually remove it after the
checkout is gone. Omarchy leaves that symlink in place.

To undo only one piece: `strata-bridge remove-hook`, or `strata-bridge forget <id>`. Removing a model
with `omarchy models remove strata-<id>` also works; it is then not re-created behind your back (add
it again to bring it back).

## Compatibility

| Component | Version | Verification |
| --- | --- | --- |
| Omarchy | 4.6.0 | Plugin install, fast-forward update, hook path, and removal checked with a temporary home and stubbed shell IPC. |
| `omarchy-local-ai` | 0.22.0 | Unchanged sync, port preservation when a row is missing, manifest rejection, and recovery checked with the installed engine and a test manifest in a temporary home. |
| Strata | Terminal 0.1.75.0 / CLI 0.2.28 | Versions recorded in issue #6. Strata was unavailable for this check. The minimum supported version and behavior on older versions remain unverified. |

Sync checks new and updated manifests when it writes them. A compatibility failure during a write
is reported for that model, and sync continues with the remaining models. After that pass, regular
sync checks that the installed engine's `omarchy models status --json` lists each registered
manifest as a text model. The extra check runs only when all those manifests already have valid
ports, because the engine can allocate ports while producing JSON. When a port is missing or
invalid, sync skips both the extra check and the final status refresh, and reports the port error
through its usual error path. `sync --dry-run` skips the extra check.

Compatibility failures appear as sync errors and as a warning in the bar widget. Run
`strata-bridge sync` for details or to retry after an update. An engine error can also come from
local state or another model's manifest. A successful `strata-bridge forget` clears the saved
warning if it names the model being removed. Global warnings are reevaluated on the next sync.

In a temporary home, Omarchy's post-update runner logged a bridge hook failure and ran the next
hook. The engine status command for existing manifests has a 15-second timeout. A full OS update,
a live desktop check, and a second machine remain untested. After Omarchy or Strata updates, rerun
the tests below and record the versions and results here.

## Known limits

- The engine does not know the model's memory use until it has been started once; until then the
  start check uses the `--peak-*` values or a default (the smaller of 10.4 GiB and 85% of VRAM).
- The engine can refuse to start a Strata model if another model leaves too little available memory.
- `omarchy models update`/`remove` knows nothing about Strata's files; `remove` only drops the
  manifest and unit (Strata's model files are never deleted).
- Real model start through `omarchy models start` and share/pair over Tailscale still need a hardware
  smoke test. The integration tests exercise these paths with stand-ins.

## Tests

From the plugin folder:

    python3 -m unittest discover -s tests -v     # everything Python
    node --test tests/report.test.js             # Report.js (also run once by the Python suite)

Nothing real is touched. Every test works in a temporary `HOME` that is removed afterwards, with fake
`systemctl`, `podman` and `tailscale` first on `PATH` (`tests/fakebin`): no real units, manifests, key,
Tailscale, or GPU model. Strata is only ever run as `serve --engine mock` (no GPU, no model).

| File | Needs | Covers |
| --- | --- | --- |
| `tests/test_bridge_unit.py` | Python | the key (made once, also across processes), unit text, manifest validation, the server check |
| `tests/test_plugin.py` | Python (Node and `omarchy` are optional) | manifest, JSON syntax, `i18n` keys, QML strings, `Report.js` |
| `tests/test_bridge_engine.py` | `omarchy-local-ai`, a supported GPU; Strata for `EndToEnd` and `StrataPlan` | the real engine reading what the bridge writes, start, share, pair, stop, remove |
| `tests/report.test.js` | Node | `Report.js` |

The engine tests are skipped, never failed, when what they need is missing, and the test output says
what: `omarchy-local-ai` not on `PATH`, `strata` not in `~/.local/bin` or on `PATH`, or no supported
GPU in `omarchy models profile` (a container, a CI runner and a sandbox have none). To see what a
machine without them runs, set `STRATA_BRIDGE_TEST_NO_ENGINE=1` and/or `STRATA_BRIDGE_TEST_NO_STRATA=1`;
nothing else changes. `test_manifest_validates` is skipped without `omarchy`, and `test_report_js`
without Node.

GitHub Actions (`.github/workflows/ci.yml`) runs what needs none of that: the unit tests, `Report.js`,
the `en`/`ja` key check, the JSON syntax check, `pyflakes`, and a secrets scan (gitleaks). The engine
tests are therefore skipped there. On an Omarchy machine run the whole suite before a release.

Two checks need an Omarchy desktop and are done by hand, not in CI:

    omarchy plugin validate "$PWD"               # prints nothing and exits 0 when the manifest is valid
    omarchy agent look plugin "$PWD" --out /tmp/strata-bridge.png

The second renders the bar widget on a strip of the real bar and prints QML errors, if any; open the PNG
and check that the icon shows.

## What to propose upstream

Drafts of these, with the checks made so far, are in [docs/upstream-proposals.md](docs/upstream-proposals.md).
Nothing has been posted; posting needs the owner's approval.

- A documented extension point in `omarchy-local-ai`: a "foreign runtime" manifest (`runtime`,
  `exec`, `ready`) so a third-party server can be listed, started and shared without hand-writing a
  unit and ports row.
- `status_record` should skip (and report) a malformed manifest instead of failing for every model.
- Let the post-start authentication check and `unchecked` be part of the documented manifest contract.
- Do not delete `/local-ai/*` serve routes the engine did not create (this is why a separate
  publisher cannot work today).

## サポートと変更履歴

対応環境と報告先は[サポートガイド](docs/support.md)を参照してください。[コントリビューションガイド](CONTRIBUTING.md) · [変更履歴](CHANGELOG.md)

## License

[Mozilla Public License 2.0](LICENSE) (SPDX: `MPL-2.0`). The `LICENSE` file at the root applies to
every file in this repository; the source files carry no separate header.
