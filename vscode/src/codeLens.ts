import * as vscode from "vscode";

export class PyDaemonCodeLensProvider implements vscode.CodeLensProvider {
  provideCodeLenses(document: vscode.TextDocument): vscode.ProviderResult<vscode.CodeLens[]> {
    if (document.languageId !== "python") return [];
    const enabled = vscode.workspace.getConfiguration("pydaemon").get<boolean>("codeLens", true);
    if (!enabled) return [];
    return [
      new vscode.CodeLens(new vscode.Range(0, 0, 0, 0), {
        title: "▶ Run via daemon",
        command: "pydaemon.run",
      }),
    ];
  }
}
