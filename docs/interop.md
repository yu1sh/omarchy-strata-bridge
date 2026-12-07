# Interoperability review

Issue #7. Static review of the public README and source at the revisions linked below. Runtime coexistence and tailnet routing were untested.

Strata Bridge registers existing Strata models as `strata-<id>` with Omarchy's packaged local-model engine. The engine tracks them through model manifests, user systemd units and `ports.json`. The units run `strata serve` on IPv4 loopback. The packaged engine handles sharing and pairing. [Bridge implementation](../bin/strata-bridge) · [Packaged engine sharing behavior](threat-model.md#tailscale-経由の公開範囲)

| Project | Main use and process state | Possible conflicts with Strata Bridge |
| --- | --- | --- |
| [Strata Control README](https://github.com/schmittcn/omarchy-strata-control/blob/7b22325a1f740658a0a7a6f835219458f4f33bd8/README.md) · [Runtime helper](https://github.com/schmittcn/omarchy-strata-control/blob/7b22325a1f740658a0a7a6f835219458f4f33bd8/strata-profiles.py) | Omarchy bar controls for starting, stopping and monitoring Strata models, with per-model overrides. It tracks its own `omarchy-<id>` profiles and runtime instance IDs, and guards stops with owner and instance IDs. The Bridge uses its own systemd lifecycle. | Starting the same model through both can launch two processes loading the same weights. Starts can fail if the listeners overlap on the same port, and different ports still leave both processes competing for GPU memory and compute. The reviewed widget and helper have no Tailscale Serve integration. |
| [0xSero Local AI README](https://github.com/0xSero/omarchy-local-ai/blob/a6328d9715caa397328a26145973afe6ec7e7f49/README.md) · [Deployment CLI](https://github.com/0xSero/omarchy-local-ai/blob/a6328d9715caa397328a26145973afe6ec7e7f49/bin/omarchy-local-ai) | Omarchy bar workflow for choosing hardware-matched models, serving them in Docker behind a keyed OpenAI-compatible gateway, launching coding agents and sharing on the tailnet. It tracks deployment state in `~/.local/state/omarchy/local-ai/deploy/<id>/` and manages its own Docker containers. Its CLI is also named `omarchy-local-ai`; if selected in place of the packaged engine, it lacks the Bridge's expected model registry interface. | Overlapping model families use separate deployments and can be loaded twice. Docker GPU allocation checks do not cover the Bridge's host Strata process, so the same GPU can be oversubscribed. The gateway publishes on `127.0.0.1:12434–12449`, skipping listening ports at allocation time. A Bridge start can still collide if its assigned port matches, including when starts race. |

For models with sharing enabled, Tailscale Serve forwards HTTPS requests under `/local-ai/strata-<id>` to the packaged engine's HTTP proxy on loopback. 0xSero Local AI publishes the root of `https://<host>:<allocated-port>` directly to its Docker gateway. The defaults use different HTTPS ports. If configured to share a listener, a replacement of the same Serve path or a port-wide `off` can disrupt the other deployment.

## Plugin IDs

On 2026-12-07, the public plugin manifests at the reviewed revisions identified
0xSero Local AI as `sero.local-ai` and Strata Control as
`io.github.schmittcn.strata-control`. Both IDs differ from the bridge's
`yu1sh.strata-bridge`, so the ID-based checkout names are distinct. This check
covers the manifest IDs. Runtime coexistence remains unverified.
[0xSero Local AI manifest](https://github.com/0xSero/omarchy-local-ai/blob/a6328d9715caa397328a26145973afe6ec7e7f49/manifest.json) ·
[Strata Control manifest](https://github.com/schmittcn/omarchy-strata-control/blob/7b22325a1f740658a0a7a6f835219458f4f33bd8/manifest.json) ·
[Strata Bridge manifest](../manifest.json)
