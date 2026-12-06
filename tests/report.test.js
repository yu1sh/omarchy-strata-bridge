// Run: node --test tests/report.test.js
const test = require("node:test")
const assert = require("node:assert")
const fs = require("node:fs")
const path = require("node:path")

const source = fs.readFileSync(path.join(__dirname, "..", "Report.js"), "utf8").replace(/^\.pragma library\s*$/m, "")
const Report = new Function(source + "\nreturn { safeText, notificationText, glyph, parseSync, parseStatus, parseDashboard }")()

test("safeText removes markup, control characters and shortens", () => {
  assert.strictEqual(Report.safeText('<img src="https://example.invalid/tracker"> hi\u0000\u001b[31m'), "img src=\"https://example.invalid/tracker\" hi [31m")
  assert.ok(!/[<>&]/.test(Report.safeText("<b>x</b> &amp; y")))
  assert.strictEqual(Report.safeText("a".repeat(500), 20).length, 20)
  assert.strictEqual(Report.safeText(null), "")
})

test("the service passes sanitized title and body as notification text arguments", () => {
  const service = fs.readFileSync(path.join(__dirname, "..", "Service.qml"), "utf8")
  const [, handler] = service.match(/function notify\(title, body\) \{([\s\S]*?)^  \}/m)
  const notify = new Function("title", "body", "Report", "Util", handler)
  const calls = []
  const Util = { execArgv: argv => calls.push(argv) }

  notify("\u0000<>--sample", "\n -sample " + "x".repeat(220), Report, Util)
  notify(" Ready ", "Text with - inside", Report, Util)
  notify("", "", Report, Util)
  assert.deepStrictEqual(calls, [
    ["omarchy-notification-send", " --sample", " -sample " + "x".repeat(190) + "…"],
    ["omarchy-notification-send", "Ready", "Text with - inside"],
    ["omarchy-notification-send", "", ""]
  ])
})

test("parseSync keeps counts and cleaned lines only", () => {
  const report = Report.parseSync(JSON.stringify({ ok: false, changed: ["a", "b"], errors: ["<script>bad</script>\n"], warnings: [], notes: [], models: [] }))
  assert.strictEqual(report.ok, false)
  assert.strictEqual(report.changed, 2)
  assert.ok(!/[<>]/.test(report.errors[0]))
  assert.strictEqual(Report.parseSync("not json"), null)
  assert.strictEqual(Report.parseSync("[]"), null)
  assert.deepStrictEqual(Report.parseSync('{"ok":true}'), { ok: true, changed: 0, errors: [], warnings: [], strataMissing: false })
})

test("parseSync distinguishes missing Strata from an empty registry without reporting failure", () => {
  const missing = Report.parseSync('{"ok":true,"strata":false,"models":[]}')
  const empty = Report.parseSync('{"ok":true,"strata":true,"models":[]}')
  assert.deepStrictEqual(missing, { ok: true, changed: 0, errors: [], warnings: [], strataMissing: true })
  assert.deepStrictEqual(empty, { ...missing, strataMissing: false })
})

test("parseStatus counts models, running ones and problems", () => {
  const status = Report.parseStatus(JSON.stringify({ models: [{ id: "x", unit: "active" }, { id: "y", unit: "inactive" }, { id: "z", unit: "activating" }], problems: ["p"], strata: true, engine: true }))
  assert.deepStrictEqual(status, { total: 3, running: 2, problems: 1, strataMissing: false, engineMissing: false, engineCheckFailed: false })
  assert.strictEqual(Report.parseStatus("{}"), null)
})

test("parseStatus distinguishes missing Strata from zero models without adding a problem", () => {
  const empty = { total: 0, running: 0, problems: 0, strataMissing: false, engineMissing: false, engineCheckFailed: false }
  assert.deepStrictEqual(Report.parseStatus('{"models":[],"strata":false,"engine":true}'), { ...empty, strataMissing: true })
  assert.deepStrictEqual(Report.parseStatus('{"models":[],"strata":true,"engine":true}'), empty)
  assert.deepStrictEqual(Report.parseStatus('{"models":[]}'), empty)
  assert.deepStrictEqual(Report.parseStatus('{"models":[],"strata":false,"engine":false}'), {
    ...empty, problems: 1, strataMissing: true, engineMissing: true
  })
})

test("parseStatus counts missing Strata as a problem when a model is registered", () => {
  const status = { models: [{ unit: "inactive" }], strata: false, engine: true }
  assert.deepStrictEqual(Report.parseStatus(JSON.stringify(status)), {
    total: 1, running: 0, problems: 1, strataMissing: true, engineMissing: false, engineCheckFailed: false
  })
  assert.strictEqual(Report.parseStatus(JSON.stringify({ ...status, engine: false })).problems, 1)
})

test("parseStatus exposes a failed engine check through the existing problem count", () => {
  const status = Report.parseStatus('{"models":[{}],"problems":["engine rejected the manifest"],"engine":true,"engine_check_failed":true}')
  assert.deepStrictEqual(status, { total: 1, running: 0, problems: 1, strataMissing: false, engineMissing: false, engineCheckFailed: true })
})

test("parseDashboard projects model states, loopback endpoints, sharing and structured warnings", () => {
  const status = {
    models: [
      { id: "strata-ready", unit: "active", port: 12001, shared: true, manifest: true, unit_file: true, source_exists: true },
      { id: "strata-broken", unit: "failed", port: null, source_exists: false },
      { id: "strata-old\n", unit: "unknown", removed: true }
    ],
    strata: false, engine: false, engine_check_failed: true
  }
  assert.deepStrictEqual(Report.parseDashboard(JSON.stringify(status)), {
    rows: [
      { name: "strata-ready", state: "active", endpoint: "http://127.0.0.1:12001", shared: true, problems: [] },
      { name: "strata-broken", state: "failed", endpoint: "", shared: false, problems: ["incomplete", "sourceMissing"] },
      { name: "strata-old", state: "removed", endpoint: "", shared: false, problems: ["legacyId"] }
    ],
    warnings: ["strataMissing", "engineMissing", "engineCheckFailed"]
  })
})

test("parseDashboard accepts zero registrations", () => {
  assert.deepStrictEqual(Report.parseDashboard('{"models":[]}'), { rows: [], warnings: [] })
})

test("parseDashboard rejects broken and oversized status payloads", () => {
  for (const text of ["{", "null", "{}", '{"models":[null]}', '{"models":[{}]}', " ".repeat(1048577)])
    assert.strictEqual(Report.parseDashboard(text), null)
})

test("parseDashboard cleans display names and validates the endpoint port", () => {
  const status = { models: [{ id: "\u0000 <a>&b\u001b ", unit: "mystery", port: "12001", shared: "true" }] }
  const { rows: [row] } = Report.parseDashboard(JSON.stringify(status))
  assert.strictEqual(row.name, "a b")
  assert.strictEqual(row.state, "unknown")
  assert.strictEqual(row.endpoint, "")
  assert.strictEqual(row.shared, false)
})

test("parseDashboard preserves model slugs that resemble credentials", () => {
  const ids = [
    "strata-qwen3-coder-30b-a3b-instruct-q4-k-m-gguf",
    "strata-flask-7b",
    "strata-disk-cache",
    "strata-disk-" + "x".repeat(20),
    "strata-sk-" + "x".repeat(15),
    "strata-" + "x".repeat(53)
  ]
  const dashboard = Report.parseDashboard(JSON.stringify({ models: ids.map(id => ({ id })) }))
  assert.deepStrictEqual(dashboard.rows.map(row => row.name), ids)
})

test("parseDashboard removes key candidates at the start of a name or after punctuation", () => {
  const secret = "sk-" + "x".repeat(20)
  const bridgeToken = "aB0_".repeat(10) + "xY9"
  const ids = [secret, "demo." + secret, "demo " + bridgeToken, bridgeToken, "x".repeat(61)]
  const dashboard = Report.parseDashboard(JSON.stringify({ models: ids.map(id => ({ id })) }))
  assert.deepStrictEqual(dashboard.rows.map(row => row.name), ["", "demo.", "demo", "", ""])
})

test("parseDashboard removes credential-shaped names and discards sensitive fields", () => {
  const secret = "sk-" + "x".repeat(24)
  const bridgeToken = "y".repeat(43)
  const status = {
    problems: [secret, bridgeToken],
    engine_check_failed: true,
    models: [
      { id: "demo " + secret, name: secret, source: secret, unit: secret, port: bridgeToken, error: secret },
      { id: "demo " + bridgeToken, credential: bridgeToken }
    ]
  }
  const dashboard = Report.parseDashboard(JSON.stringify(status))
  assert.deepStrictEqual(dashboard.rows.map(row => row.name), ["demo", "demo"])
  assert.deepStrictEqual(dashboard.warnings, ["engineCheckFailed"])
  assert.ok(!JSON.stringify(dashboard).includes(secret))
  assert.ok(!JSON.stringify(dashboard).includes(bridgeToken))
})

test("the widget tooltip distinguishes engine availability from compatibility", () => {
  const widget = fs.readFileSync(path.join(__dirname, "..", "BarWidget.qml"), "utf8")
  const [, binding] = widget.match(/tooltipText: \{([\s\S]*?)^    \}/m)
  const tooltip = new Function("root", "strings", "Commons", binding)
  const strings = { t: key => key, tn: key => ({ arg: number => `${key} ${number}` }) }
  const Commons = { I18n: { formatNumber: String } }
  const render = status => tooltip(Report.parseStatus(JSON.stringify(status)), strings, Commons)

  assert.strictEqual(render({ models: [], engine: true }), "tooltip.none")
  assert.strictEqual(render({ models: [], engine: false }), "tooltip.none\nengine.missing")
  assert.strictEqual(render({ models: [], engine: false, strata: false }), "strata.missing\nengine.missing")
  assert.strictEqual(render({ models: [{}], engine: true, engine_check_failed: true, problems: ["details"] }),
    "tooltip.models 1 · tooltip.running 0 · tooltip.problems 1\nengine.checkFailed")
})

test("the bar glyph changes when there is a problem, not only its color", () => {
  const widget = fs.readFileSync(path.join(__dirname, "..", "BarWidget.qml"), "utf8")
  const [idle, urgent] = [Report.glyph(0), Report.glyph(1)]

  assert.notStrictEqual(idle, urgent)
  assert.strictEqual(Report.glyph(5), urgent)
  // WidgetButton paints a single private-use icon through its icon path, so both must stay one code point.
  for (const glyph of [idle, urgent]) assert.strictEqual(Array.from(glyph).length, 1)
  assert.match(widget, /text: Report\.glyph\(root\.problems\)\n\s+active: root\.problems > 0/)
})

test("the widget button is an accessible button named by the translated tooltip", () => {
  const widget = fs.readFileSync(path.join(__dirname, "..", "BarWidget.qml"), "utf8")
  const [, button] = widget.match(/Ui\.WidgetButton \{([\s\S]*?)^  \}/m)

  assert.match(button, /Accessible\.role: Accessible\.Button/)
  assert.match(button, /Accessible\.name: tooltipText/)
})

test("the mouse press and the accessible press action start the same sync", () => {
  const widget = fs.readFileSync(path.join(__dirname, "..", "BarWidget.qml"), "utf8")
  const [, body] = widget.match(/function requestSync\(\) \{([\s\S]*?)^  \}/m)
  const requestSync = new Function("syncProcess", body)

  const [, press] = widget.match(/onPressed: function\(mouseButton\) \{([\s\S]*?)^    \}/m)
  assert.match(widget, /Accessible\.onPressAction: root\.requestSync\(\)/)

  const syncProcess = { running: false }
  requestSync(syncProcess)
  assert.strictEqual(syncProcess.running, true)

  const onPressed = new Function("mouseButton", "root", "Qt", press)
  const Qt = { LeftButton: 1, RightButton: 2, MiddleButton: 4 }
  const root = { bar: {}, dashboardOpen: false, requestSync: () => requestSync(syncProcess) }
  syncProcess.running = false
  onPressed(Qt.LeftButton, root, Qt)
  assert.strictEqual(syncProcess.running, true)
  assert.strictEqual(root.dashboardOpen, false)
  syncProcess.running = false
  onPressed(Qt.RightButton, root, Qt)
  assert.strictEqual(root.dashboardOpen, true)
  assert.strictEqual(syncProcess.running, false)
  onPressed(Qt.RightButton, root, Qt)
  assert.strictEqual(root.dashboardOpen, false)
  onPressed(Qt.MiddleButton, root, Qt)
  assert.strictEqual(syncProcess.running, true)
})

test("the service reports the change count before falling back to the Strata setup hint", () => {
  const service = fs.readFileSync(path.join(__dirname, "..", "Service.qml"), "utf8")
  const [, handler] = service.match(/onExited: function\(exitCode\) \{([\s\S]*?)^    \}/m)
  const onExited = new Function("exitCode", "Report", "syncOutput", "root", "strings", "Commons", handler)
  const strings = {
    t: key => key,
    tn: (key, count) => ({ arg: number => `${key} ${count} ${number}` })
  }
  const Commons = { I18n: { formatNumber: String } }
  const notifications = []
  const root = { notify: (...args) => notifications.push(args) }

  onExited(0, Report, { text: '{"ok":true,"strata":false,"changed":["a","b"]}' }, root, strings, Commons)
  onExited(0, Report, { text: '{"ok":true,"strata":false,"changed":[]}' }, root, strings, Commons)
  assert.deepStrictEqual(notifications, [
    ["notify.synced.title", "notify.synced.body 2 2"],
    ["notify.strataMissing.title", "strata.missing"]
  ])
})
