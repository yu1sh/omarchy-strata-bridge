# Runtime verification (Issue #8)

## Plugin lifecycle on Omarchy 4.6.0-1

Run these steps with a disposable `HOME` and stubbed shell IPC. Use a checkout
whose remote branch is still at the revision installed by `plugin add` so the
update can fast-forward by one commit.

1. Run `omarchy plugin add https://github.com/yu1sh/omarchy-strata-bridge --enable --yes`.
   Confirm the checkout is at `$HOME/.config/omarchy/plugins/yu1sh.strata-bridge`,
   named after the manifest ID.
2. In that checkout, run `./bin/strata-bridge install-hook`. Record `git rev-parse HEAD`,
   then run `git switch --detach HEAD^` in the disposable checkout. Run
   `omarchy plugin update yu1sh.strata-bridge --yes` and confirm `HEAD` returns to
   the recorded revision and the helper remains available at the hook's path.
3. Run `./bin/strata-bridge uninstall --yes` and confirm that
   `$HOME/.config/omarchy/hooks/post-update.d/50-strata-bridge` is gone. From
   outside the checkout, run `omarchy plugin remove yu1sh.strata-bridge --yes`
   and confirm the checkout is gone.

The ID-based placement, fast-forward, helper path, and both removals were verified
with stubbed IPC.

## Post-update hook

In a separate disposable `HOME`, run the checkout's
`bin/strata-bridge install-hook` with no models configured. Run the actual `omarchy hook post-update` command and check
for `$HOME/.local/state/omarchy/strata-bridge/registry.json`. The registry was
created. A full OS update and hook behavior with configured models were untested.

## Widget preview

From a checkout of `main` at `1feea15`, run
`omarchy agent look plugin "$PWD" --out /tmp/strata-bridge.png`. The command
exited with code 0, reported a 25 × 24 widget, and produced a 480 × 128 PNG.
This was a standalone preview. Plugin enablement in a running shell and tooltip
behavior were untested.

## Hardware checklist

These checks are pending. Use an Omarchy test host and, for pairing, a second
machine on a test tailnet. Use accounts and models you can remove. Record
component versions before and after updates. In the commands below,
`$model` and `$second` are two registered IDs, `$unit` is
`omarchy-agent-local-model-$model.service`, and `$manifest` is
`$HOME/.local/state/omarchy/agent-local/models/$model.json`.
Set `$peer` to the model host's Tailscale name, `$share_url` to the model's
published HTTPS URL without the trailing `/v1`, `$trusted_config` and
`$second_config` to trusted local run configs, `$preset` to the Strata launch
preset name, and `$pair_user` to the login name of the SSH account that shared
the model. Record only redacted results.

| Check | Commands and actions | Expected result | Result |
| --- | --- | --- | --- |
| Clean install and preset discovery (#5) | Run `strata-bridge sync` and `strata-bridge status` before installing Strata. After installing it, run `strata-bridge list` before launching presets. Then run `strata launch --preset "$preset"` for a stock preset and run `strata-bridge add --preset "$preset"`, followed by the start, share, and pair checks below. | The clean install reports missing Strata. Discovery shows no candidates before a preset is launched. The launched preset registers and can be started, authenticated, and used by the peer. | |
| Post-update hook (#6, #8) | On the test host, run `strata-bridge install-hook`, then `omarchy update` with a registered model. Use `inotifywait -e access "$HOME/.config/omarchy/hooks/post-update.d/50-strata-bridge"` in a second terminal if available, and check the update output and `strata-bridge status`. Repeat on a test setup where Strata is unavailable. | The updater invokes the hook and bridge sync. A missing Strata or failed sync leaves the update able to finish. | |
| Shell and bar (#8) | Run `omarchy plugin enable yu1sh.strata-bridge`, add the widget in shell plugin settings, and run `omarchy restart shell`. Hover, left-click, change the theme, and right-click the widget. Compare with `strata-bridge status --json`. | The widget loads after restart, shows current counts, runs sync on left-click, and opens the dashboard on right-click. The tooltip and warning glyph remain readable after changing themes. | |
| Panel states (#8) | Run `omarchy models start "$model"` and `omarchy models stop "$model"`, checking the Local Models panel during and after each transition. Repeat a start with a deliberately non-starting test profile, then run `omarchy models logs "$model"`. Inspect the Bridge dashboard with no registrations, with a healthy model, and with a missing config on the test host. Toggle Share in the Local Models panel. | The Local Models panel reflects activating, active, failed, and stopped states, offers the model logs, and updates sharing. The dashboard shows the empty state, model status, and config warning where applicable. | |
| Withdraw and re-share (#8) | Run `omarchy models share "$model"`, followed by `omarchy models share --off "$model"`. After each, run `tailscale serve status` and `curl -fsS "${share_url%/local-ai/*}/local-ai/models.json"` from the peer, if the listing route is available. Share again and repeat after reboot and after a unit restart. | The model's route and listing entry disappear when withdrawn and return on re-share. Record whether the remaining listing route stays available and whether shares persist or require renewal after reboot or restart. | |
| First start and measured memory (#8) | After a fresh registration, run `jq '{unchecked, observed, variant}' "$manifest"` before and after `omarchy models start "$model"`, then again after `strata-bridge sync`. | The first successful start clears `unchecked` and records observed GPU and RAM use. Sync preserves the measurement and uses it for the default GPU estimate where applicable. | |
| Long-running use (#8) | On the client, run `omarchy models pair "$peer"` and `omarchy agent --local-model "$peer/$model"`. Use a multi-hour session with large contexts, tool calls, streaming, and reasoning. | Responses and tool calls continue over the session. Record length, stalls, disconnects, and any summary failures. | |
| Different network (#8) | On the client, repeat pairing and agent use on a different network, then run `tailscale ping "$peer"`. Attempt a relayed path in the test environment. | Pairing and inference work from the other network. Record direct or DERP routing, latency, and time to first token. | |
| VRAM and two registrations (#5, #8) | Run `strata-bridge add "$trusted_config"` and `strata-bridge add "$second_config"` for two models that fit individually but exceed available VRAM together. Run `omarchy models start "$model"` and then `omarchy models start "$second"`. | Both registrations succeed. The engine refuses the second start with its memory guidance, and the first model keeps serving. | |
| Uninstall and re-register (#8) | Stop the test models with `omarchy models stop "$model"` and `omarchy models stop "$second"`. Run `strata-bridge uninstall --yes`, check `tailscale serve status` and the paths in the [uninstall guide](../README.md#uninstall), then run `strata-bridge add "$trusted_config"` and start again. | Cleanup removes the bridge-owned hook, registrations, units, port rows, derived configs, and shares. It leaves the lock and Strata source data. Re-registration starts normally. | |
| Install, update, and remove on a second machine (#4) | Run `omarchy plugin add https://github.com/yu1sh/omarchy-strata-bridge --enable --yes`. Use the helper from the installed checkout to install the hook and register a model. Run `omarchy plugin update yu1sh.strata-bridge --yes` after a new commit lands and run sync. Check the hook and `systemctl --user cat "$unit"`. On this disposable setup, compare the [uninstall guide](../README.md#uninstall) paths before and after `omarchy plugin remove yu1sh.strata-bridge --yes` alone. | The checkout uses the manifest ID. Hook and unit paths point to that checkout after updating. Removal deletes the plugin checkout. Record which generated units, manifests, hook, registry, and any helper symlink remain. Restore the checkout and use the documented cleanup sequence. | |
| Key handling and listener | Run the key check below while the model is active and run `ss -ltnp` on the host. | Strata listens on `127.0.0.1` at the assigned port. The key is absent from process arguments and the unit journal. Where readable, it appears in Strata's environment by design. Record any occurrence in other process environments, including children spawned by the run config. | |
| Serve unavailable (#5) | On a test tailnet where Serve prerequisites have yet to be enabled, run `omarchy models share "$model"` and `tailscale serve status`. After the admin follows the [Serve setup steps](../README.md#troubleshooting), retry sharing. | The initial attempt reports the Serve failure, such as `tailscale serve didn't answer`. The retry succeeds and the Serve route appears. | |
| SSH account and alternate home (#5) | From the peer, try `omarchy models pair "$peer"` with a mismatched login or unavailable sshd. With SSH enabled, retry as `omarchy models pair "$pair_user@$peer"` for the sharing account. Repeat the host checks using a test account with a non-default home. | Failure identifies the SSH problem. Pairing with the correct account succeeds, and generated paths follow the test account's home. | |
| Crash and restart (#5, #8) | Run `systemctl --user show "$unit" -p MainPID -p NRestarts -p Restart -p RestartUSec -p StartLimitBurst -p StartLimitIntervalUSec`. On the test host, run `kill -KILL "$(systemctl --user show "$unit" -p MainPID --value)"`. Check the unit, panel, and peer listing during and after restart. | The service restarts after the configured delay and the model serves again. The panel reflects the interruption and recovery. Record whether repeated failures trigger the configured start limit. | |
| Versions and hardware (#5, #6) | Record `pacman -Q omarchy omarchy-local-ai`, `strata --version`, and `omarchy models profile`. Repeat the relevant start, sync, and pairing checks after an Omarchy or Strata update and on available NVIDIA, AMD, and CPU-only hosts. | Record which versions and hardware complete the checks, the reported memory estimates, and the diagnostics for unsupported combinations. Minimum Strata version remains unverified until tested. | |

To check for the key without printing it or placing it in a command argument,
run this on the model host while the unit is active. Report counts and whether
the main process was readable. Other processes may be unreadable under the
test account.

```bash
python3 - "$unit" <<'PY'
from pathlib import Path
import subprocess
import sys

unit = sys.argv[1]
pid = subprocess.check_output(
    ["systemctl", "--user", "show", unit, "-p", "MainPID", "--value"],
    text=True,
).strip()
key = (Path.home() / ".config/omarchy/agent-local/key").read_bytes().strip()
if not pid.isdecimal() or pid == "0" or not key:
    raise SystemExit("Start the test unit and check that the key file is populated.")

for name in ("cmdline", "environ"):
    main_readable = False
    main = other = unreadable = 0
    for entry in Path("/proc").glob(f"[0-9]*/{name}"):
        try:
            contents = entry.read_bytes()
        except (ProcessLookupError, FileNotFoundError, PermissionError):
            unreadable += 1
            continue
        if entry.parent.name == pid:
            main_readable = True
            main = contents.count(key)
        elif key in contents:
            other += 1
    print(name, "main readable:", main_readable, "main matches:", main,
          "other processes with matches:", other, "unreadable:", unreadable)

journal = subprocess.check_output(["journalctl", "--user", "-u", unit, "--no-pager"])
print("journal key matches:", journal.count(key))
PY
```
