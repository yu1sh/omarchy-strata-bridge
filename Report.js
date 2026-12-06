.pragma library

// Strip control characters and markup delimiters before sizing notification text and model names.
function safeText(text, limit) {
  var s = String(text === undefined || text === null ? "" : text)
  s = s.replace(/[\u0000-\u001f\u007f<>&]/g, " ").replace(/\s+/g, " ").trim()
  var max = limit || 160
  return s.length > max ? s.slice(0, max - 1) + "…" : s
}

function notificationText(text, limit) {
  var max = limit || 160
  var sanitized = safeText(text, max)
  // The notification CLI also parses options in the description slot.
  return sanitized.charAt(0) === "-" ? " " + safeText(sanitized, max - 1) : sanitized
}

// The bar glyph: a robot at rest, a warning sign when something needs attention, so the problem cue
// does not rest on color alone. Both are single Material Design icons, so the widget keeps its size.
function glyph(problems) {
  return String.fromCodePoint(problems > 0 ? 0xf0026 : 0xf06a9)
}

function count(value) {
  return Array.isArray(value) ? value.length : 0
}

// The JSON `strata-bridge sync --json` prints, reduced to what the service reports.
function parseSync(text) {
  try {
    var report = JSON.parse(text)
    if (!report || typeof report !== "object" || Array.isArray(report)) return null
    var errors = Array.isArray(report.errors) ? report.errors.map(function(line) { return safeText(line) }) : []
    var warnings = Array.isArray(report.warnings) ? report.warnings.map(function(line) { return safeText(line) }) : []
    return { ok: report.ok === true && errors.length === 0, changed: count(report.changed), errors: errors, warnings: warnings,
      strataMissing: report.strata === false }
  } catch (e) {
    return null
  }
}

// The JSON `strata-bridge status --json` prints, reduced to counts and setup warnings.
function parseStatus(text) {
  try {
    var status = JSON.parse(text)
    if (!status || typeof status !== "object" || !Array.isArray(status.models)) return null
    var running = 0
    for (var i = 0; i < status.models.length; i++) {
      var model = status.models[i]
      if (model && (model.unit === "active" || model.unit === "activating")) running++
    }
    var problems = Array.isArray(status.problems) ? status.problems.length : 0
    var strataMissing = status.strata === false
    var engineMissing = status.engine === false
    if (engineMissing || (strataMissing && status.models.length > 0)) problems++
    return { total: status.models.length, running: running, problems: problems, strataMissing: strataMissing,
      engineMissing: engineMissing, engineCheckFailed: status.engine_check_failed === true }
  } catch (e) {
    return null
  }
}

function parseDashboard(text) {
  if (typeof text !== "string" || text.length > 1048576) return null
  var status
  try {
    status = JSON.parse(text)
  } catch (e) {
    return null
  }
  if (!status || !Array.isArray(status.models)) return null

  var warnings = []
  if (status.strata === false) warnings.push("strataMissing")
  if (status.engine === false) warnings.push("engineMissing")
  if (status.engine_check_failed === true) warnings.push("engineCheckFailed")

  var units = ["active", "activating", "deactivating", "inactive", "failed"]
  var rows = []
  for (var i = 0; i < status.models.length; i++) {
    var model = status.models[i]
    if (!model || typeof model.id !== "string") return null
    // Redact token-shaped text before cleanup or truncation can split it.
    var name = model.id
    if (name.length > 60 || !/^[a-z0-9]+(-[a-z0-9]+)*$/.test(name))
      name = name.replace(/[A-Za-z0-9_-]{43,}/g, "")
    name = safeText(name.replace(/(^|[^A-Za-z0-9])sk-[A-Za-z0-9_-]{16,}/gi, "$1"), 100)
    var port = Number.isInteger(model.port) && model.port >= 1024 && model.port <= 65535 ? model.port : null
    var state = model.removed === true ? "removed" : units.indexOf(model.unit) >= 0 ? model.unit : "unknown"
    var problems = []
    // The raw problem strings can include paths or credentials. Use their structured causes.
    if (model.id.endsWith("\n")) problems.push("legacyId")
    if (model.removed !== true && (model.manifest !== true || model.unit_file !== true || port === null))
      problems.push("incomplete")
    if (model.source_exists === false) problems.push("sourceMissing")
    rows.push({ name: name, state: state, endpoint: port === null ? "" : "http://127.0.0.1:" + port,
      shared: model.shared === true, problems: problems })
  }
  return { rows: rows, warnings: warnings }
}
