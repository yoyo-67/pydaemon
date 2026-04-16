import * as vscode from "vscode";
import * as fs from "node:fs";
import * as path from "node:path";
import { isRunRunning } from "./runnerState";

/** Walk upward for .pydaemon.json, return resolved socket path. */
function findSocket(): string {
  const editor = vscode.window.activeTextEditor;
  let dir = editor ? path.dirname(editor.document.uri.fsPath) : (vscode.workspace.workspaceFolders?.[0]?.uri.fsPath ?? process.cwd());
  for (let i = 0; i < 20; i++) {
    const cfg = path.join(dir, ".pydaemon.json");
    if (fs.existsSync(cfg)) {
      try {
        return JSON.parse(fs.readFileSync(cfg, "utf-8")).socket_path || "/tmp/pydaemon.sock";
      } catch { return "/tmp/pydaemon.sock"; }
    }
    const parent = path.dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  return "/tmp/pydaemon.sock";
}

type NodeKind = "header" | "action" | "setting" | "status";

interface PyDaemonNode {
  kind: NodeKind;
  label: string;
  description?: string;
  icon?: string;
  command?: string;
  args?: any[];
  children?: PyDaemonNode[];
}

export class PyDaemonSidebarProvider implements vscode.TreeDataProvider<PyDaemonNode> {
  private _onDidChange = new vscode.EventEmitter<void>();
  readonly onDidChangeTreeData = this._onDidChange.event;

  refresh() { this._onDidChange.fire(); }

  getTreeItem(node: PyDaemonNode): vscode.TreeItem {
    const item = new vscode.TreeItem(
      node.label,
      node.children && node.children.length > 0
        ? vscode.TreeItemCollapsibleState.Expanded
        : vscode.TreeItemCollapsibleState.None,
    );
    if (node.description) item.description = node.description;
    if (node.icon) item.iconPath = new vscode.ThemeIcon(node.icon);
    if (node.command) item.command = { title: node.label, command: node.command, arguments: node.args };
    item.contextValue = node.kind;
    return item;
  }

  getChildren(node?: PyDaemonNode): PyDaemonNode[] {
    if (node) return node.children ?? [];

    const socket = findSocket();
    const running = fs.existsSync(socket);
    const statusLabel = isRunRunning() ? "running..." : running ? "daemon on" : "daemon off";
    const statusIcon = isRunRunning() ? "loading~spin" : running ? "check" : "circle-slash";

    return [
      {
        kind: "header",
        label: "Status",
        icon: "pulse",
        children: [
          { kind: "status", label: statusLabel, icon: statusIcon, description: socket },
        ],
      },
      {
        kind: "header",
        label: "Actions",
        icon: "zap",
        children: [
          { kind: "action", label: "Run current file",  icon: "play",    command: "pydaemon.run" },
          { kind: "action", label: running ? "Stop daemon" : "Start daemon", icon: running ? "stop" : "debug-start", command: running ? "pydaemon.stop" : "pydaemon.start" },
          { kind: "action", label: "Restart daemon",   icon: "refresh", command: "pydaemon.restart" },
          { kind: "action", label: "Toggle output",    icon: "output",  command: "pydaemon.toggleOutput" },
          { kind: "action", label: "Show info",        icon: "info",    command: "pydaemon.info" },
        ],
      },
      {
        kind: "header",
        label: "Configure",
        icon: "gear",
        children: [
          { kind: "setting", label: "Edit keyboard shortcuts", icon: "keyboard",
            command: "workbench.action.openGlobalKeybindings", args: ["pydaemon"] },
          { kind: "setting", label: "Edit extension settings", icon: "settings-gear",
            command: "workbench.action.openSettings", args: ["pydaemon"] },
          { kind: "setting", label: "Open .pydaemon.json",     icon: "file-code",
            command: "pydaemon.openConfig" },
        ],
      },
    ];
  }
}
