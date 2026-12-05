// Run: node --test tests/report.test.js
const test = require("node:test")
const assert = require("node:assert")
const fs = require("node:fs")
const path = require("node:path")

const source = fs.readFileSync(path.join(__dirname, "..", "Report.js"), "utf8").replace(/^\.pragma library\s*$/m, "")
const Report = new Function(source + "\nreturn { safeText, parseSync, parseStatus }")()

test("safeText removes markup, control characters and shortens", () => {
  assert.strictEqual(Report.safeText('<img src="https://example.invalid/tracker"> hi\u0000\u001b[31m'), "img src=\"https://example.invalid/tracker\" hi [31m")
  assert.ok(!/[<>&]/.test(Report.safeText("<b>x</b> &amp; y")))
  assert.strictEqual(Report.safeText("a".repeat(500), 20).length, 20)
  assert.strictEqual(Report.safeText(null), "")
})

test("parseSync keeps counts and cleaned lines only", () => {
  const report = Report.parseSync(JSON.stringify({ ok: false, changed: ["a", "b"], errors: ["<script>bad</script>\n"], warnings: [], notes: [], models: [] }))
  assert.strictEqual(report.ok, false)
  assert.strictEqual(report.changed, 2)
  assert.ok(!/[<>]/.test(report.errors[0]))
  assert.strictEqual(Report.parseSync("not json"), null)
  assert.strictEqual(Report.parseSync("[]"), null)
  assert.strictEqual(Report.parseSync(JSON.stringify({ ok: true, changed: [], errors: [], warnings: [] })).ok, true)
})

test("parseStatus counts models, running ones and problems", () => {
  const status = Report.parseStatus(JSON.stringify({ models: [{ id: "x", unit: "active" }, { id: "y", unit: "inactive" }, { id: "z", unit: "activating" }], problems: ["p"], strata: true, engine: true }))
  assert.deepStrictEqual(status, { total: 3, running: 2, problems: 1 })
  assert.strictEqual(Report.parseStatus("{}"), null)
  assert.strictEqual(Report.parseStatus(JSON.stringify({ models: [], strata: false, engine: true })).problems, 1)
})
