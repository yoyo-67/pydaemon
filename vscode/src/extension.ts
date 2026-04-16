import * as vscode from "vscode";
import * as runner from "./runner";
import * as daemon from "./daemon";
import * as output from "./output";
import * as decoration from "./decoration";
import * as statusBar from "./statusBar";
import { PyDaemonCodeLensProvider } from "./codeLens";
import { runCliJson } from "./cli";
import { InfoResult } from "./types";

export function activate(context: vscode.ExtensionContext) {
  context.subscriptions.push(
    vscode.commands.registerCommand("pydaemon.run", () => runner.run()),
    vscode.commands.registerCommand("pydaemon.reset", () => runner.reset()),
    vscode.commands.registerCommand("pydaemon.start", () => daemon.start()),
    vscode.commands.registerCommand("pydaemon.stop", () => daemon.stop()),
    vscode.commands.registerCommand("pydaemon.restart", () => daemon.restart()),
    vscode.commands.registerCommand("pydaemon.toggleOutput", () => output.toggle()),
    vscode.commands.registerCommand("pydaemon.info", async () => {
      try {
        const info = await runCliJson<InfoResult>(["info"]);
        const ch = vscode.window.createOutputChannel("pydaemon info", { log: false } as any);
        ch.appendLine(JSON.stringify(info, null, 2));
        ch.show(true);
      } catch (e: any) {
        vscode.window.showErrorMessage(`pydaemon info: ${e.message}`);
      }
    }),
  );

  context.subscriptions.push(
    vscode.languages.registerCodeLensProvider(
      { language: "python", scheme: "file" },
      new PyDaemonCodeLensProvider(),
    ),
  );

  statusBar.setup(context);

  context.subscriptions.push({ dispose: () => { output.dispose(); decoration.dispose(); } });
}

export function deactivate() {
  output.dispose();
  decoration.dispose();
}
