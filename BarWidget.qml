import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Report.js" as Report

// A bar indicator for the Strata models registered as Omarchy local models. It shows the counts
// strata-bridge reports (never model names or paths, which are other programs' text); clicking asks
// for a sync; a problem turns it urgent. Nothing runs until the bar loads it or it is clicked.
BarWidget {
  id: root
  moduleName: "yu1sh.strata-bridge"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  property int total: 0
  property int running: 0
  property int problems: 0

  readonly property string bridge: String(Qt.resolvedUrl("bin/strata-bridge")).replace(/^file:\/\//, "")

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  function refresh() {
    if (!statusProcess.running) statusProcess.running = true
  }

  Component.onCompleted: refresh()

  Process {
    id: statusProcess
    command: [root.bridge, "status", "--json"]
    stdout: StdioCollector { id: statusOutput; waitForEnd: true }
    onExited: {
      var status = Report.parseStatus(statusOutput.text)
      if (!status) return
      root.total = status.total
      root.running = status.running
      root.problems = status.problems
    }
  }

  Process {
    id: syncProcess
    command: [root.bridge, "sync", "--quiet"]
    onExited: root.refresh()
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: "󰚩"
    active: root.problems > 0
    tooltipText: root.total === 0
      ? strings.t("tooltip.none")
      : strings.tn("tooltip.models", root.total).arg(Commons.I18n.formatNumber(root.total))
        + " · " + strings.tn("tooltip.running", root.running).arg(Commons.I18n.formatNumber(root.running))
        + (root.problems > 0 ? " · " + strings.tn("tooltip.problems", root.problems).arg(Commons.I18n.formatNumber(root.problems)) : "")
    onPressed: function(mouseButton) {
      if (!syncProcess.running) syncProcess.running = true
    }
  }
}
