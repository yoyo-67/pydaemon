import * as vscode from "vscode";
import * as fs from "node:fs";
import * as path from "node:path";
import { runCli } from "./cli";

let terminal: vscode.Terminal | undefined;

function cliPath(): string {
  return vscode.workspace.getConfiguration("pydaemon").get<string>("cliPath") || "pydaemon";
}

/** Walk upward from active editor (or workspace root) for .pydaemon.json's directory. */
function findConfigDir(): string {
  const editor = vscode.window.activeTextEditor;
  let dir = editor ? path.dirname(editor.document.uri.fsPath) : (vscode.workspace.workspaceFolders?.[0]?.uri.fsPath ?? process.cwd());
  for (let i = 0; i < 20; i++) {
    if (fs.existsSync(path.join(dir, ".pydaemon.json"))) return dir;
    const parent = path.dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  return vscode.workspace.workspaceFolders?.[0]?.uri.fsPath ?? process.cwd();
}

export function start(): void {
  if (terminal && terminal.exitStatus === undefined) {
    vscode.window.showInformationMessage("pydaemon: daemon terminal already open");
    terminal.show();
    return;
  }

  const cwd = findConfigDir();
  terminal = vscode.window.createTerminal({
    name: "pydaemon serve",
    cwd,
    shellPath: cliPath(),
    shellArgs: ["serve", "--cwd", cwd],
  });
  terminal.show(true);
}

export async function stop(): Promise<void> {
  if (terminal && terminal.exitStatus === undefined) {
    terminal.dispose();
    terminal = undefined;
    vscode.window.showInformationMessage("pydaemon: stopped");
    return;
  }
  try {
    await runCli(["stop"], { cwd: findConfigDir() });
    vscode.window.showInformationMessage("pydaemon: stopped");
  } catch (e: any) {
    vscode.window.showErrorMessage(`pydaemon: ${e.message}`);
  }
}

export function restart(): void {
  stop().then(() => setTimeout(start, 500));
}
