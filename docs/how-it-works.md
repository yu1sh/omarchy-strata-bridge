# How Strata Bridge works

For each model registered with `strata-bridge add`, the bridge prepares three
pieces of state that share the same model ID. The bridge uses the packaged
`omarchy-local-ai` engine as installed.

| Piece | Location | How Omarchy uses it |
| --- | --- | --- |
| Model manifest | `~/.local/state/omarchy/agent-local/models/strata-<id>.json` | Lists the model as installed, with its context and memory requirements. |
| systemd user unit | `~/.config/systemd/user/omarchy-agent-local-model-strata-<id>.service` | Gives `omarchy models start` and `stop` the service to control. |
| Port row | `~/.local/state/omarchy/agent-local/ports.json` | Records the engine's port allocation for the model. The unit uses that port when it starts Strata on `127.0.0.1`. |

The unit calls `strata-bridge run <id>` to launch `strata serve` with a derived
copy of the run config. The source config stays in place. After launch,
`strata-bridge wait-ready` checks that `/v1/models` rejects a request without
the key, accepts one with it, and lists the registered ID. The engine performs
its own authentication check on the first start while the manifest is marked
`unchecked`.

## Sharing and pairing

The manifest, port row, and running unit give the packaged engine the same
information it uses for its own models. `omarchy models share <id>` publishes
a Tailscale Serve route under `/local-ai/<id>` to the engine's loopback proxy.
The proxy forwards requests and their authorization headers to Strata, which
enforces the key on the model API. See the
[threat model](threat-model.md#tailscale-経由の公開範囲) for the unauthenticated
routes and tailnet access rules.

`omarchy models pair <host>` uses SSH to retrieve the engine's share
information and API key from the account that shared the model. The client
stores the key in `~/.config/omarchy/agent-local/remotes/<host>.key` (mode
`0600`). A running shared model is available to the client as `<host>/<id>`.

## Why the key is required

The engine and paired clients use the same host key for the model API. The
host copy is in `~/.config/omarchy/agent-local/key`. The bridge creates it with
mode `0600` if it is missing. The unit passes the key to Strata in its
`STRATA_API_KEY` environment variable. The manifest, unit file, and derived
config carry no key value. Treat the server process environment as sensitive.
See the [key handling notes](../README.md#how-the-api-key-is-handled).
