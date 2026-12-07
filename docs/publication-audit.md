# Publication audit

Issue #2. Reviewed the worktree and all six commits reachable from the local refs
at `ba1c9b8`. Publication still needs a decision on historical identities and a
smoke test on a supported Omarchy desktop.

## History and provenance

- Gitleaks 8.30.0 found no credential matches in the worktree or full reachable
  history. A separate scan of all distinct historical blob/path pairs, current
  files and commit headers/messages checked credential forms, email, host and
  tailnet names, user paths and IP literals. Network and key-like hits in files
  were loopback, wildcard binds or synthetic fixtures. Python slice syntax
  also matched the IPv6 pattern. The historical README retains a
  machine-specific example path relative to home.
- Commit metadata contains author and co-author identities, with email fields
  outside GitHub's noreply domain. Confirm that these identities may be
  published or handle them in the release history. This audit kept the history
  intact and records no matched values. The scan covers locally reachable
  history and the current worktree.
- The bridge was designed against the engine's manifest, unit, state and CLI
  contract. The previous atomic writer shared a short implementation sequence
  with the installed MIT-licensed engine. The current writer uses a different
  implementation. A comparison of six consecutive nonblank, non-comment lines
  found no matches in the reviewed bridge sources and main tests against the
  installed engine, 203 installed Omarchy QML/JS files or Strata's CLI entry and
  server files. Shorter idioms, interface strings and historical overlap remain
  visible. The comparison covers those sources only. Confirm provenance and
  notice requirements for the exact original upstream revisions before
  publishing history. [Engine contract](https://github.com/omacom/omarchy-local-ai/blob/master/docs/engine.md),
  [engine license](https://github.com/omacom/omarchy-local-ai/blob/master/LICENSE),
  [Strata CLI](https://github.com/Niko1221/Strata/blob/main/docs/TERMINAL.md).

## Environment and structure

| Area | Assumption or override |
| --- | --- |
| Host | Linux user systemd, Python 3.8+ for the bridge CLI, Omarchy shell/Quickshell modules, and an engine-supported GPU. State and config paths follow the engine's home-relative layout, including systemd, Quadlet and the post-update hook. The bridge uses that layout even with XDG overrides. |
| Engine and Strata | `STRATA_BRIDGE_ENGINE` and `STRATA_BRIDGE_STRATA` override executable lookup only. The bridge builds the `strata serve` arguments without appending arguments from the environment. Defaults use `PATH`, with the packaged engine fallback in `/usr/bin` and Strata searched in `~/.local/bin` first. The generated hook and unit embed the helper's resolved path. Tests use `tests/fakebin/fake-strata` to return preset names for `launch --list-presets --output json`. When real Strata is available, the integration sandbox separately generates a wrapper that adds `--engine mock` to its `serve` calls. The sandbox also uses fake systemd, Podman and Tailscale. |
| Models | A supplied run config or a slugged, previously launched preset in `~/.local/state/strata/launch` selects the model and engine. ID, display name and memory estimates have CLI overrides. Defaults include a 32,768-token context fallback and admission estimates derived from the selected GPU and total system RAM. Test model names and profile data are fixtures. |
| Network | The bridge binds to IPv4 loopback and takes the port from the engine. Sharing and pairing are engine operations. The proxy port asserted in tests belongs to the engine contract. |

Keep the single executable for now. Its path, manifest, unit, discovery, runner
and CLI sections are reviewable in place. Splitting modules would change
deployment and add diff churn without improving the fixes in this audit.

## File operations and recovery

- Registry, derived profile, manifest, unit and hook replacements use
  same-directory temporary files and atomic rename. The shared key uses
  exclusive publication and mode 0600. Owned manifests, units and hooks are
  checked before mutation. Corrupt registries stop writes. Uninstall retains
  the lock inode and removes named artifacts, preserving unrelated state.
- The bridge validates the port table before invoking the engine's `status --json`.
  It stops on malformed input, including invalid UTF-8, without rewriting the
  table. After engine rejection, rollback restores the previous manifest and
  removes only the newly allocated model row from a valid port table.
- On a failed `daemon-reload`, the bridge restores the previous unit file and
  attempts another reload. Sync retries when systemd reports a stale or missing
  unit definition, even if the file matches.
- Before invoking the engine to unshare a model, cleanup records a pending
  unshare in the registry. A retry repeats unshare even if the engine already
  dropped the ID from its local list. Cleanup clears and saves the pending
  record after successful unsharing and before removing local files, so
  retries of local cleanup can proceed offline.
- A legacy ID ending in one newline remains visible in the registry. Sync
  skips that entry and continues with valid IDs. Forget accepts the exact
  stored legacy ID for cleanup, and uninstall also processes it. New IDs stay
  strict.
- Locks serialize bridge registry mutations and coordinate manifest changes
  with engine lifecycle commands. Operations across files remain incremental.
  A failed sync can leave a valid manifest awaiting a unit, and interrupted
  uninstall can leave unprocessed registrations. The upstream port allocator
  can also write outside the lifecycle lock, so concurrent upstream status
  writers can race with a port update. Power-loss durability, recovery with a
  live systemd manager, races with direct systemd commands, and
  handling of a failed final engine status refresh remain unverified or
  incomplete.
- Readiness probes connect directly to loopback. The bridge removes the
  top-level Strata key fields from the derived profile and passes the engine
  key in the server environment. The source profile is trusted and other
  settings are copied through. Live Strata key precedence and the published
  Tailscale route still need verification.

## Verification

- Python unittest ran 51 cases on both Python 3.8.20 and 3.15.2, with 32
  passing and 19 skipped on each. The CLI help ran on Python 3.8.20. The Omarchy
  manifest validator ran. Strata was absent and the engine reported no supported
  GPU, so live engine/Strata tests were skipped. Some existing tests emit
  `ResourceWarning` for unclosed handles.
- Node passed all three Report.js tests and syntax checks. Pyflakes, mypy with
  `--check-untyped-defs`, Python syntax checks, Qt `qmllint` with the installed
  Omarchy imports, ShellCheck and `bash -n` for the generated hook, and static
  systemd unit verification passed. Omarchy 4.6.0 and omarchy-local-ai 0.22.0
  were available for this review.
- Desktop widget rendering, real systemd start/stop, model readiness on GPU,
  and share/pair plus cleanup on a real Tailscale network remain unverified.

## History rescan on 2026-12-07

Scanned 43 commits reachable from local refs outside the original audit range
with `git log --all -p --format=fuller ^ba1c9b8`. Counts include occurrences in
commit metadata and diff context, additions, and deletions. The checked main
revision was `eb2bd87`.

| Pattern | Occurrences | Affected commits | Disposition |
| --- | ---: | ---: | --- |
| Absolute home path matching `/home/[a-z]` | 0 | 0 | No finding. |
| Email address using a GitHub noreply domain | 14 | 14 | Commit metadata. No finding. |
| Email address outside GitHub's noreply domain | 87 | 43 | Present (43 commits). Confirm publication consent before publishing history. |
| `sk-` marker | 11 | 2 | Test data and text documenting or implementing redaction. No credential finding. |
| `ts.net` references | 6 | 3 | Placeholder host references in tests and documentation. No actual tailnet name found. |
| Longer `sk-` tokens, GitHub and AWS token prefixes, PEM private-key headers | 0 | 0 | No finding for the checked patterns. |

The email finding concerns author, committer, or co-author fields. The scan
kept the history intact and records no matched personal values.
