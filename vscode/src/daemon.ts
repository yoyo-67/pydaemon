import * as vscode from "vscode";
import { runCli } from "./cli";

let terminal: vscode.Terminal | undefined;

function cliPath(): string {
  return vscode.workspace.getConfiguration("pydaemon").get<string>("cliPath") || "pydaemon";
}

export function start(): void {
  if (terminal && terminal.exitStatus === undefined) {
    vscode.window.showInformationMessage("pydaemon: daemon terminal already open");
    terminal.show();
    return;
  }

  const cwd = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
  terminal = vscode.window.createTerminal({
    name: "pydaemon serve",
    cwd,
    shellPath: cliPath(),
    shellArgs: ["serve"],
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
  // Fallback: ask CLI (uses PID file)
  try {
    await runCli(["stop"]);
    vscode.window.showInformationMessage("pydaemon: stopped");
  } catch (e: any) {
    vscode.window.showErrorMessage(`pydaemon: ${e.message}`);
  }
}

export function restart(): void {
  stop().then(() => setTimeout(start, 500));
}
