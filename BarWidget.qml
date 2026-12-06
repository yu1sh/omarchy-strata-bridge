import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons as Commons
import qs.Ui as Ui
import "Report.js" as Report

// A bar indicator for the Strata models registered as Omarchy local models. It shows the counts
// strata-bridge reports (never model names or paths, which are other programs' text); clicking asks
// for a sync; a problem turns it urgent and swaps the glyph for a warning sign. Nothing runs until the bar loads it or it is clicked.
Ui.BarWidget {
  id: root
  moduleName: "yu1sh.strata-bridge"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  property int total: 0
  property int running: 0
  property int problems: 0
  property bool strataMissing: false
  property bool engineMissing: false
  property bool engineCheckFailed: false
  property bool refreshPending: false
  property bool dashboardOpen: false

  readonly property string bridge: String(Qt.resolvedUrl("bin/strata-bridge")).replace(/^file:\/\//, "")

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }
  Commons.WatchedFile {
    path: Quickshell.env("HOME") + "/.local/state/omarchy/strata-bridge/registry.json"
    onTextChanged: Qt.callLater(root.refresh)
  }

  function refresh() {
    if (statusProcess.running) root.refreshPending = true
    else statusProcess.running = true
  }

  function requestSync() {
    if (!syncProcess.running) syncProcess.running = true
  }

  function close() { dashboardOpen = false }

  Component.onCompleted: refresh()

  Process {
    id: statusProcess
    command: [root.bridge, "status", "--json"]
    stdout: StdioCollector { id: statusOutput; waitForEnd: true }
    onExited: {
      var status = Report.parseStatus(statusOutput.text)
      if (status) {
        root.total = status.total
        root.running = status.running
        root.problems = status.problems
        root.strataMissing = status.strataMissing
        root.engineMissing = status.engineMissing
        root.engineCheckFailed = status.engineCheckFailed
      }
      if (root.refreshPending) {
        root.refreshPending = false
        Qt.callLater(root.refresh)
      }
    }
  }

  Process {
    id: syncProcess
    command: [root.bridge, "sync", "--quiet"]
    onExited: root.refresh()
  }

  Ui.WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: Report.glyph(root.problems)
    active: root.problems > 0
    Accessible.role: Accessible.Button
    Accessible.name: tooltipText
    tooltipText: {
      if (root.total === 0) {
        var hint = root.strataMissing ? strings.t("strata.missing") : strings.t("tooltip.none")
        if (root.engineMissing) hint += "\n" + strings.t("engine.missing")
        return hint
      }
      var counts = strings.tn("tooltip.models", root.total).arg(Commons.I18n.formatNumber(root.total))
        + " · " + strings.tn("tooltip.running", root.running).arg(Commons.I18n.formatNumber(root.running))
        + (root.problems > 0 ? " · " + strings.tn("tooltip.problems", root.problems).arg(Commons.I18n.formatNumber(root.problems)) : "")
      if (root.engineCheckFailed) counts += "\n" + strings.t("engine.checkFailed")
      if (root.strataMissing) counts += "\n" + strings.t("strata.missing")
      return counts
    }
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton && root.bar) root.dashboardOpen = !root.dashboardOpen
      else root.requestSync()
    }
    Accessible.onPressAction: root.requestSync()
  }

  Ui.PopupCard {
    id: dashboardPopup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.dashboardOpen
    contentWidth: fittedContentWidth(Commons.Style.space(440))
    contentHeight: fittedContentHeight(Commons.Style.space(360))

    Panel {
      anchors.fill: parent
      opened: dashboardPopup.open
    }
  }
}
