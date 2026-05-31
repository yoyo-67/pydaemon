import * as vscode from "vscode";
import * as fs from "node:fs";
import * as path from "node:path";
import * as runner from "./runner";
import * as daemon from "./daemon";
import * as output from "./output";
import * as decoration from "./decoration";
import * as statusBar from "./statusBar";
import { PyDaemonCodeLensProvider } from "./codeLens";
import { PyDaemonSidebarProvider } from "./sidebar";
import { runCliJson } from "./cli";
import { InfoResult } from "./types";

function findConfigFile(): string | null {
  const editor = vscode.window.activeTextEditor;
  let dir = editor ? path.dirname(editor.document.uri.fsPath) : (vscode.workspace.workspaceFolders?.[0]?.uri.fsPath ?? process.cwd());
  for (let i = 0; i < 20; i++) {
    const cfg = path.join(dir, ".pydaemon.json");
    if (fs.existsSync(cfg)) return cfg;
    const parent = path.dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  return null;
}

export function activate(context: vscode.ExtensionContext) {
  const sidebar = new PyDaemonSidebarProvider();
  const refresh = () => sidebar.refresh();

  const runWithRefresh = async () => { try { await runner.run(); } finally { refresh(); } };

  const infoChannel = vscode.window.createOutputChannel("pydaemon info");
  context.subscriptions.push(infoChannel);

  context.subscriptions.push(
    vscode.commands.registerCommand("pydaemon.run", runWithRefresh),
    vscode.commands.registerCommand("pydaemon.reset", () => { runner.reset(); refresh(); }),
    vscode.commands.registerCommand("pydaemon.start", () => { daemon.start(); setTimeout(refresh, 1500); }),
    vscode.commands.registerCommand("pydaemon.stop", async () => { await daemon.stop(); refresh(); }),
    vscode.commands.registerCommand("pydaemon.restart", () => { daemon.restart(); setTimeout(refresh, 2000); }),
    vscode.commands.registerCommand("pydaemon.toggleOutput", () => output.toggle()),
    vscode.commands.registerCommand("pydaemon.refreshSidebar", refresh),
    vscode.commands.registerCommand("pydaemon.info", async () => {
      try {
        const info = await runCliJson<InfoResult>(["info"]);
        infoChannel.clear();
        infoChannel.appendLine(JSON.stringify(info, null, 2));
        infoChannel.show(true);
      } catch (e: any) {
        vscode.window.showErrorMessage(`pydaemon info: ${e.message}`);
      }
    }),
    vscode.commands.registerCommand("pydaemon.openConfig", async () => {
      const cfg = findConfigFile();
      if (!cfg) {
        const create = await vscode.window.showInformationMessage(
          "No .pydaemon.json found. Create one?",
          "Create", "Cancel",
        );
        if (create !== "Create") return;
        const root = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
        if (!root) return;
        const newPath = path.join(root, ".pydaemon.json");
        fs.writeFileSync(newPath, JSON.stringify({
          socket_path: "/tmp/pydaemon.sock",
          python: "./venv/bin/python",
        }, null, 2) + "\n");
        vscode.window.showTextDocument(vscode.Uri.file(newPath));
        return;
      }
      vscode.window.showTextDocument(vscode.Uri.file(cfg));
    }),
  );

  context.subscriptions.push(
    vscode.languages.registerCodeLensProvider(
      { language: "python", scheme: "file" },
      new PyDaemonCodeLensProvider(),
    ),
    vscode.window.registerTreeDataProvider("pydaemon.sidebar", sidebar),
    vscode.window.onDidChangeActiveTextEditor(refresh),
  );

  // Refresh sidebar on a 3s tick to catch daemon socket appearing/disappearing
  const tick = setInterval(refresh, 3000);
  context.subscriptions.push({ dispose: () => clearInterval(tick) });

  statusBar.setup(context);

  context.subscriptions.push({ dispose: () => { output.dispose(); decoration.dispose(); } });
}

export function deactivate() {
  output.dispose();
  decoration.dispose();
}
