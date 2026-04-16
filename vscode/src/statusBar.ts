import * as vscode from "vscode";
import * as fs from "node:fs";
import * as path from "node:path";
import { isRunRunning } from "./runnerState";

let item: vscode.StatusBarItem | undefined;
let timer: NodeJS.Timeout | undefined;

function findProjectSocket(): string {
  // Walk upward from active editor's dir for .pydaemon.json
  const editor = vscode.window.activeTextEditor;
  let dir = editor ? path.dirname(editor.document.uri.fsPath) : (vscode.workspace.workspaceFolders?.[0]?.uri.fsPath ?? process.cwd());
  for (let i = 0; i < 20; i++) {
    const candidate = path.join(dir, ".pydaemon.json");
    if (fs.existsSync(candidate)) {
      try {
        const parsed = JSON.parse(fs.readFileSync(candidate, "utf-8"));
        return parsed.socket_path || "/tmp/pydaemon.sock";
      } catch { return "/tmp/pydaemon.sock"; }
    }
    const parent = path.dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  return "/tmp/pydaemon.sock";
}

function update() {
  if (!item) return;
  if (isRunRunning()) {
    item.text = "D:running..";
    item.backgroundColor = new vscode.ThemeColor("statusBarItem.warningBackground");
    return;
  }
  const socket = findProjectSocket();
  if (fs.existsSync(socket)) {
    item.text = "D:on";
    item.backgroundColor = undefined;
  } else {
    item.text = "D:off";
    item.backgroundColor = undefined;
  }
}

export function setup(context: vscode.ExtensionContext) {
  const enabled = vscode.workspace.getConfiguration("pydaemon").get<boolean>("statusBar", true);
  if (!enabled) return;

  item = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 100);
  item.command = "pydaemon.toggleOutput";
  item.tooltip = "pydaemon status (click to toggle output)";
  item.show();
  context.subscriptions.push(item);

  update();
  const pollMs = vscode.workspace.getConfiguration("pydaemon").get<number>("statusPollMs", 2000);
  timer = setInterval(update, pollMs);
  context.subscriptions.push({ dispose: () => { if (timer) clearInterval(timer); } });
}

export function refresh() { update(); }
