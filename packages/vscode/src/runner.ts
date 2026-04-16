import * as vscode from "vscode";
import * as path from "node:path";
import { runCliJson } from "./cli";
import { RunResult } from "./types";
import * as decoration from "./decoration";
import * as output from "./output";
import { isRunRunning, setRunRunning } from "./runnerState";
import { refresh as refreshStatus } from "./statusBar";

export async function run(): Promise<void> {
  if (isRunRunning()) {
    vscode.window.showWarningMessage("pydaemon: script already running");
    return;
  }

  const editor = vscode.window.activeTextEditor;
  if (!editor || editor.document.languageId !== "python") {
    vscode.window.showWarningMessage("pydaemon: not a Python file");
    return;
  }

  const doc = editor.document;
  const filepath = doc.uri.fsPath;
  const cwd = path.dirname(filepath);

  const args = ["run", filepath, "--cwd", cwd];
  let stdin: string | undefined;
  if (doc.isDirty || doc.isUntitled) {
    args.push("--code-from-stdin");
    stdin = doc.getText();
  }

  setRunRunning(true);
  decoration.setRunning(doc.uri);
  refreshStatus();

  try {
    const result = await runCliJson<RunResult>(args, { stdin });
    if (result.ok) {
      decoration.setSuccess(doc.uri, result.duration_ms);
    } else {
      decoration.setError(doc.uri);
    }
    output.render(result);
    if (!result.used_daemon) {
      vscode.window.showWarningMessage(
        "pydaemon: ran in fallback (direct python) mode — daemon not running. Start the daemon for fast runs.",
      );
    }
  } catch (e: any) {
    decoration.setError(doc.uri);
    vscode.window.showErrorMessage(`pydaemon: ${e.message}`);
  } finally {
    setRunRunning(false);
    refreshStatus();
  }
}

export function reset(): void {
  setRunRunning(false);
  refreshStatus();
}
