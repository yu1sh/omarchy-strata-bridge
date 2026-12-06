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

## Still unverified

- A real `omarchy update` and an update with registered models.
- Running shell plugin enablement, tooltips, click-to-sync, theme changes, and panel states.
- Tailscale share withdrawal and re-share, including reboot, unit restart, and DERP.
- First-start authentication, measured memory write-back, VRAM contention, and multi-hour requests.
- Removal and re-registration of actual Strata models.
