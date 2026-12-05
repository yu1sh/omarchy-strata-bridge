.pragma library

// What strata-bridge prints is data, not markup: text that reaches a notification or a tooltip is
// stripped of control characters and of the characters that could start markup, and shortened.
function safeText(text, limit) {
  var s = String(text === undefined || text === null ? "" : text)
  s = s.replace(/[\u0000-\u001f\u007f<>&]/g, " ").replace(/\s+/g, " ").trim()
  var max = limit || 160
  return s.length > max ? s.slice(0, max - 1) + "…" : s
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
    return { ok: report.ok === true && errors.length === 0, changed: count(report.changed), errors: errors, warnings: warnings }
  } catch (e) {
    return null
  }
}

// The JSON `strata-bridge status --json` prints: counts only, so nothing untrusted is shown.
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
    if (status.strata === false || status.engine === false) problems++
    return { total: status.models.length, running: running, problems: problems }
  } catch (e) {
    return null
  }
}
