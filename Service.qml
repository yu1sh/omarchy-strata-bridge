import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import "Report.js" as Report

// Keeps the Strata models registered with strata-bridge in step with what omarchy models expects:
// one `strata-bridge sync` a few seconds after the shell starts, and one whenever sync() is called.
// It reads and writes only through that script, which owns the manifests, units and ports. The
// service starts nothing else and keeps no timer running.
Item {
  id: root
  visible: false

  property var shell: null

  // The last sync's outcome: null before the first, else { ok, changed, errors, warnings, strataMissing }.
  property var lastSync: null
  readonly property string bridge: String(Qt.resolvedUrl("bin/strata-bridge")).replace(/^file:\/\//, "")

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  function sync() {
    if (!syncProcess.running) syncProcess.running = true
  }

  function notify(title, body) {
    Util.execArgv(["omarchy-notification-send", Report.notificationText(title, 80), Report.notificationText(body, 200)])
  }

  Timer {
    id: startup
    interval: 5000
    repeat: false
    running: true
    onTriggered: root.sync()
  }

  Process {
    id: syncProcess
    command: [root.bridge, "sync", "--json"]
    stdout: StdioCollector { id: syncOutput; waitForEnd: true }
    onExited: function(exitCode) {
      var report = Report.parseSync(syncOutput.text)
      var failed = !report || !report.ok
      root.lastSync = report
      if (failed && (!report || report.errors.length > 0 || exitCode !== 0)) {
        root.notify(strings.t("notify.failed.title"), report && report.errors.length > 0 ? report.errors[0] : strings.t("notify.failed.body"))
      } else if (report && report.changed > 0) {
        root.notify(strings.t("notify.synced.title"), strings.tn("notify.synced.body", report.changed).arg(Commons.I18n.formatNumber(report.changed)))
      } else if (!failed && report.strataMissing) {
        root.notify(strings.t("notify.strataMissing.title"), strings.t("strata.missing"))
      }
    }
  }
}
