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

[Widget preview](images/widget-preview.png) is the actual Tokyo Night urgent capture from the fifth row, retaken after the glyph change below with the same overrides. It contains only the 240 × 68 preview strip, now showing the warning glyph in the urgent color. Every strip used the same `#16161e` preview background, including the two light palettes. Full light-theme rendering, live bar contrast and tooltip layout remain unverified. The CLI preview lacks the live bar host that supplies tooltip display and contextual colors.

## Text and localization

- `BarWidget.qml` passes `Report.glyph()` to `WidgetButton`: the robot icon normally and a warning triangle while problems are reported. `Report.parseStatus()` reduces bridge output to counts and flags. Model names, paths and problem strings never reach the tooltip. Omarchy 4.6.0 uses plain text for the button label and the bar tooltip.
- `Service.qml` sanitizes and bounds both notification text arguments through `Report.safeText()`. The follow-up adds a literal leading space to sanitized text when its first character could trigger option parsing. `Util.execArgv()` preserves that space in each argument. The Node regression checks the resulting argument array for both fields, including sanitization, truncation and unchanged ordinary text. Live notification rendering remains unverified.
- Both catalogs cover exactly the 12 referenced keys after the follow-up. All four count strings use English `one` and `other`, Japanese `other`, and a `%1` placeholder. Status and service counts call `Commons.I18n.formatNumber()` before substitution. In the running fixture, changing only its language file from English to Japanese updated the plural tooltip and engine hint without restarting Quickshell. English fallback for additional languages follows the installed `Translations` implementation. Localized separators and digits outside the tested language pair were unverified. English and Japanese cover the current scope, and further catalogs can follow demand.

## Startup and idle

`Service.qml` has one non-repeating five-second startup timer and starts sync on demand through `sync()`. The widget requests status on creation, registry text changes and sync exit. Its status and sync processes are event-driven. The installed `WatchedFile` uses a file watcher, and the widget queues one follow-up refresh if a change arrives during a status process.

An isolated 16-second Quickshell run loaded both real QML entry points against a logging bridge fixture. The log contained one `status --json` at widget creation and one `sync --json` 5.01 seconds later, with no additional bridge calls through shutdown even after the temporary language changed. This covers short idle behavior with a stable registry. Real bridge subprocess lifetimes, long-running CPU and memory use, and registry-change behavior in the live session remain unmeasured.

## Accessibility and packaging

- The zero-model tooltip now adds a localized hint when the packaged engine is missing, including when Strata is also missing. The engine compatibility check retains its separate hint. A Node regression exercises the tooltip binding for these states. The issue count and refresh triggers are unchanged. The problem cue no longer rests on color alone: see the follow-up below.
- `Report.glyph()` picks the bar glyph from the same problem count that drives the urgent color: the robot icon at rest and a warning triangle when the count is above zero. Both are single private-use icons, so `WidgetButton` keeps its icon path and the widget stays 27 × 26 in every state. Robot variants (confused, dead, angry) and a trailing `!` were rendered too. The variants were indistinguishable at bar size, and the `!` widened the widget to 31 px and left the icon path. A Node regression checks that the glyphs differ and stay one code point each, and that the widget binds the glyph and the urgent color to the same count.
- The widget's `WidgetButton` declares `Accessible.role: Accessible.Button` and `Accessible.name` equal to its `tooltipText`. That text is built only from translated catalog strings and counts, so model names, keys and error text from other programs never reach the accessible name. `Accessible.onPressAction` calls the same `requestSync()` function as the mouse `onPressed` handler, so one code path starts `strata-bridge sync --quiet`. A Node regression checks the declarations and that both handlers call `requestSync()`. The preview loader reported no QML diagnostics with them in place. Only the role, the name and the press action were set. Whether a screen reader or other assistive technology reads or activates the button on a live bar is unverified.
- In a throwaway Qt 6.12.1 program (not part of the repository) with the accessibility interface activated offscreen, an item with `Accessible.role: Accessible.Button` reported the name and the `Press` action through `QAccessibleActionInterface`. Calling `doAction("Press")` ran nothing without `Accessible.onPressAction` and ran the handler once with it. This exercised Qt's accessibility interface directly, not an AT-SPI client or the Quickshell bar.
- The installed `WidgetButton` uses pointer hover and clicks only. It declares no tab stop and no keyboard activation handler. That is Omarchy's code, outside this plugin's scope, and was left unchanged: keyboard operation of the widget is out of scope and unverified.
- The stock palette foreground and urgent red contrast against the stock background is 8.10:1 and 6.46:1 for Tokyo Night, 7.06:1 and 4.80:1 for Catppuccin Latte, and 18.62:1 and 4.21:1 for Flexoki Light. These are calculations from `colors.toml`; the actual bar may use surface overrides or transparency.
- Keep the widget optional within the same plugin. It has a separate manifest entry point, and the enabled service is loaded independently of bar placement. This supports service-only use without splitting the package. The live bar configuration was outside the test scope.

## Follow-up: non-color problem cue and accessible name

Checked on 2026-12-06 against the Issue #11 checkout on `feat/11-widget-a11y`, with Omarchy 4.6.0 and the same Quickshell as above.

Verified:

- `python3 -m unittest discover -s tests -v` and `node --test tests/report.test.js` pass, and `omarchy plugin validate "$PWD"` exits 0. The Node suite now has thirteen tests.
- `omarchy agent look plugin` rendered the idle, one-running, problem and engine-problem states from a fixture copy with a stub bridge, using a temporary `HOME` that held a copy of the Tokyo Night theme files. Each run exited 0 with no QML diagnostics and a 27 × 26 widget. The idle capture shows the robot in the foreground color, and the urgent capture shows the warning triangle in the urgent color.

Not verified:

- **Live bar:** the glyph swap, contrast and tooltip on the running bar were not looked at. The preview strip has no bar host.
- **Keyboard:** the button has no keyboard operation, and that was left out of scope.
- **Assistive technology:** no screen reader or accessibility-bus client was run. The role, name and press action are set, and Qt's own interface reports them in the throwaway program above. Whether an assistive technology reads or activates the widget is unconfirmed.
- **Resource use over time:** no long-running CPU or memory measurement was made.
- **Other themes:** the new glyph was rendered only in Tokyo Night. The two light palettes and their contrast were not re-rendered. The warning triangle's shape does not depend on theme color.

Full Issue #11 acceptance remains open for those items and for the manual checks listed above.

## Main branch check on 2026-12-07

At `eb2bd87`, the tip of `main` at the time of the check:

- `omarchy plugin validate "$PWD"` exited 0 with empty stdout and stderr.
- `omarchy agent look plugin "$PWD" --set problems=1 --out "$tmpdir/preview.png"`
  exited 0 and reported a 27 × 26 logical widget. It saved a 240 × 68 PNG as
  `preview.png` in the temporary directory (shown here as `$tmpdir`). The
  monitor probe printed a jq parse error before the CLI continued with its
  offscreen fallback. The temporary directory was removed after the check.

Both commands used a temporary HOME and XDG directories. Neither accessed the
live desktop account’s `~/.config`. The preview ran outside the live shell
session. Live bar and tooltip behavior remain unverified.
