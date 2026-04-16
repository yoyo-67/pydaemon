import * as vscode from "vscode";
import { RunResult } from "./types";
import * as path from "node:path";

let channel: vscode.OutputChannel | undefined;

function getChannel(): vscode.OutputChannel {
  if (!channel) {
    channel = vscode.window.createOutputChannel("pydaemon");
  }
  return channel;
}

export function render(result: RunResult): void {
  const ch = getChannel();
  ch.clear();
  const name = path.basename(result.script);
  const status = result.ok ? "✔ success" : "✘ error";
  const duration = `${(result.duration_ms / 1000).toFixed(2)}s`;

  ch.appendLine(`# ${name}  ${status}  ${duration}`);
  ch.appendLine("─".repeat(60));
  ch.appendLine("");

  if (result.output) {
    if (!result.ok) ch.appendLine("-- stdout before error --");
    ch.appendLine(result.output);
  }

  if (!result.ok && result.error) {
    ch.appendLine("");
    ch.appendLine("-- traceback --");
    ch.appendLine(result.error);
  }

  ch.show(true);
}

export function toggle(): void {
  getChannel().show(true);
}

export function dispose(): void {
  channel?.dispose();
  channel = undefined;
}
