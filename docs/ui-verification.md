# Issue #11 UI verification

Reviewed on 2026-12-06 at commit `5eacfec` with Omarchy 4.6.0, Qt Base and Declarative 6.12.1, and Quickshell 0.3.2.r7.g2b4501a. The review follows the `omarchy-make-plugin` guidance. Preview and runtime checks used temporary homes, an isolated offscreen Quickshell, and fixture bridge commands.

## Validation and preview

`omarchy plugin validate "$PWD"` exited 0 on the checkout. The baseline plugin unittest and standalone `Report.js` suites passed eight tests each. After the notification and tooltip fixes, the suites passed eight and ten tests respectively.

`omarchy agent look plugin <fixture-dir> --out <file>` rendered each state below. The fixture copied the checkout's manifest, QML, JS and catalogs. Its bridge returned no status payload so startup could run without overwriting the properties supplied by `--set`. Each command exited 0, reported a 27 × 26 widget, and emitted no plugin QML diagnostics. The monitor probe emitted a jq parse error when pointed away from the live Hyprland session, and the CLI took its offscreen fallback.

| Theme palette | Language | State | Overrides |
| --- | --- | --- | --- |
| Tokyo Night | English | Empty | Defaults |
| Catppuccin Latte | English | One running model | `total=1 running=1` |
| Flexoki Light | Japanese | Problems and failed engine check | `total=1234 running=2 problems=1 engineCheckFailed=true` |
| Tokyo Night | Japanese | Missing Strata with no models | `strataMissing=true` |
| Tokyo Night | English | Registered models with problems, missing Strata and failed engine check | `total=3 running=0 problems=2 strataMissing=true engineCheckFailed=true` |
| Tokyo Night | English | Zero models with an engine problem | `problems=1` |

[Widget preview](images/widget-preview.png) is the actual Tokyo Night urgent capture from the fifth row. It contains only the 240 × 68 preview strip. The robot glyph was visible, and the Tokyo Night urgent and default captures showed different glyph colors. Every strip used the same `#16161e` preview background, including the two light palettes. Full light-theme rendering, live bar contrast and tooltip layout remain unverified. The CLI preview lacks the live bar host that supplies tooltip display and contextual colors.

## Text and localization

- `BarWidget.qml` passes a fixed glyph to `WidgetButton`. `Report.parseStatus()` reduces bridge output to counts and flags. Model names, paths and problem strings never reach the tooltip. Omarchy 4.6.0 uses plain text for the button label and the bar tooltip.
- `Service.qml` sanitizes and bounds both notification text arguments through `Report.safeText()`. The follow-up adds a literal leading space to sanitized text when its first character could trigger option parsing. `Util.execArgv()` preserves that space in each argument. The Node regression checks the resulting argument array for both fields, including sanitization, truncation and unchanged ordinary text. Live notification rendering remains unverified.
- Both catalogs cover exactly the 12 referenced keys after the follow-up. All four count strings use English `one` and `other`, Japanese `other`, and a `%1` placeholder. Status and service counts call `Commons.I18n.formatNumber()` before substitution. In the running fixture, changing only its language file from English to Japanese updated the plural tooltip and engine hint without restarting Quickshell. English fallback for additional languages follows the installed `Translations` implementation. Localized separators and digits outside the tested language pair were unverified. English and Japanese cover the current scope, and further catalogs can follow demand.

## Startup and idle

`Service.qml` has one non-repeating five-second startup timer and starts sync on demand through `sync()`. The widget requests status on creation, registry text changes and sync exit. Its status and sync processes are event-driven. The installed `WatchedFile` uses a file watcher, and the widget queues one follow-up refresh if a change arrives during a status process.

An isolated 16-second Quickshell run loaded both real QML entry points against a logging bridge fixture. The log contained one `status --json` at widget creation and one `sync --json` 5.01 seconds later, with no additional bridge calls through shutdown even after the temporary language changed. This covers short idle behavior with a stable registry. Real bridge subprocess lifetimes, long-running CPU and memory use, and registry-change behavior in the live session remain unmeasured.

## Accessibility and packaging

- The zero-model tooltip now adds a localized hint when the packaged engine is missing, including when Strata is also missing. The engine compatibility check retains its separate hint. A Node regression exercises the tooltip binding for these states. The issue count and refresh triggers are unchanged. Idle and urgent use the same glyph, so the bar's persistent problem cue is color alone.
- The installed `WidgetButton` uses pointer hover and clicks. Neither the plugin nor that button declares a tab stop, keyboard activation handler, or accessible name or role for the control. Keyboard and assistive-technology interaction on a live bar were unverified.
- The stock palette foreground and urgent red contrast against the stock background is 8.10:1 and 6.46:1 for Tokyo Night, 7.06:1 and 4.80:1 for Catppuccin Latte, and 18.62:1 and 4.21:1 for Flexoki Light. These are calculations from `colors.toml`; the actual bar may use surface overrides or transparency.
- Keep the widget optional within the same plugin. It has a separate manifest entry point, and the enabled service is loaded independently of bar placement. This supports service-only use without splitting the package. The live bar configuration was outside the test scope.

The manifest and isolated widget previews passed the checks above. Full Issue #11 acceptance remains open for live rendering and interaction, long-running resource measurements, and the UI findings recorded here.
