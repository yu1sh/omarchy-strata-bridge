import QtQuick
import QtQuick.Controls as Controls
import Quickshell.Io
import qs.Commons as Commons
import "Report.js" as Report

Item {
  id: root

  property bool opened: false
  property var dashboard: null
  property bool failed: false
  readonly property string bridge: String(Qt.resolvedUrl("bin/strata-bridge")).replace(/^file:\/\//, "")
  readonly property var labels: ({
    active: strings.t("dashboard.active"),
    activating: strings.t("dashboard.activating"),
    deactivating: strings.t("dashboard.deactivating"),
    inactive: strings.t("dashboard.inactive"),
    failed: strings.t("dashboard.failed"),
    removed: strings.t("dashboard.removed"),
    unknown: strings.t("dashboard.unknown"),
    legacyId: strings.t("dashboard.legacyId"),
    incomplete: strings.t("dashboard.incomplete"),
    sourceMissing: strings.t("dashboard.sourceMissing"),
    strataMissing: strings.t("strata.missing"),
    engineMissing: strings.t("engine.missing"),
    engineCheckFailed: strings.t("engine.checkFailed")
  })

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  onOpenedChanged: {
    if (opened) {
      dashboard = null
      failed = false
    } else statusProcess.running = false
  }

  Timer {
    interval: 5000
    repeat: true
    running: root.opened
    triggeredOnStart: true
    onTriggered: {
      if (!statusProcess.running) statusProcess.running = true
    }
  }

  Process {
    id: statusProcess
    command: [root.bridge, "status", "--json"]
    stdout: StdioCollector { id: statusOutput; waitForEnd: true }
    onExited: function(exitCode) {
      if (!root.opened) return
      var next = exitCode === 0 ? Report.parseDashboard(statusOutput.text) : null
      if (JSON.stringify(next) !== JSON.stringify(root.dashboard)) root.dashboard = next
      root.failed = next === null
    }
  }

  component DashboardText: Text {
    textFormat: Text.PlainText
    wrapMode: Text.Wrap
    color: Commons.Color.popups.text
    font.family: Commons.Style.font.family
    font.pixelSize: Commons.Style.font.body
  }

  ListView {
    id: list
    anchors.fill: parent
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    spacing: Commons.Style.space(12)
    model: root.dashboard ? root.dashboard.rows : []
    readonly property real textWidth: Math.max(0, width - Commons.Style.space(14))
    Controls.ScrollBar.vertical: Controls.ScrollBar {}

    header: Column {
      width: list.textWidth
      spacing: Commons.Style.space(6)
      bottomPadding: list.spacing

      DashboardText {
        width: parent.width
        text: strings.t("dashboard.title")
        font.pixelSize: Commons.Style.font.subtitle
        font.bold: true
      }

      Repeater {
        model: root.dashboard ? root.dashboard.warnings : []
        DashboardText {
          required property string modelData
          width: parent.width
          text: root.labels[modelData]
          color: Commons.Color.urgent
        }
      }

      DashboardText {
        width: parent.width
        visible: list.count === 0
        text: root.failed ? strings.t("dashboard.unavailable")
          : root.dashboard ? strings.t("dashboard.empty") : strings.t("dashboard.loading")
      }
    }

    delegate: Column {
      id: row
      required property var modelData
      width: list.textWidth
      spacing: Commons.Style.space(3)

      DashboardText {
        width: row.width
        text: row.modelData.name || strings.t("dashboard.unnamed")
        font.bold: true
      }

      DashboardText {
        width: row.width
        text: strings.t("dashboard.statusLine").arg(root.labels[row.modelData.state])
          .arg(row.modelData.shared ? strings.t("dashboard.shared") : strings.t("dashboard.private"))
      }

      DashboardText {
        width: row.width
        visible: text.length > 0
        text: row.modelData.endpoint
      }

      DashboardText {
        width: row.width
        visible: text.length > 0
        text: row.modelData.problems.map(function(problem) { return root.labels[problem] }).join("\n")
        color: Commons.Color.urgent
      }
    }

    footer: DashboardText {
      width: list.textWidth
      topPadding: list.count > 0 ? list.spacing : 0
      text: strings.t("dashboard.monitor")
    }
  }
}
