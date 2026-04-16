import * as vscode from "vscode";

let runningType: vscode.TextEditorDecorationType | undefined;
let successType: vscode.TextEditorDecorationType | undefined;
let errorType: vscode.TextEditorDecorationType | undefined;

function init() {
  if (runningType) return;
  runningType = vscode.window.createTextEditorDecorationType({
    after: { contentText: " ⏳ running...", color: new vscode.ThemeColor("editorWarning.foreground") },
    rangeBehavior: vscode.DecorationRangeBehavior.ClosedClosed,
  });
  successType = vscode.window.createTextEditorDecorationType({
    after: { color: new vscode.ThemeColor("terminal.ansiGreen") },
    rangeBehavior: vscode.DecorationRangeBehavior.ClosedClosed,
  });
  errorType = vscode.window.createTextEditorDecorationType({
    after: { contentText: " ✘ error", color: new vscode.ThemeColor("editorError.foreground") },
    rangeBehavior: vscode.DecorationRangeBehavior.ClosedClosed,
  });
}

function findEditor(uri: vscode.Uri): vscode.TextEditor | undefined {
  return vscode.window.visibleTextEditors.find((e) => e.document.uri.toString() === uri.toString());
}

function clearAll(editor: vscode.TextEditor) {
  init();
  editor.setDecorations(runningType!, []);
  editor.setDecorations(successType!, []);
  editor.setDecorations(errorType!, []);
}

export function setRunning(uri: vscode.Uri) {
  const editor = findEditor(uri);
  if (!editor) return;
  clearAll(editor);
  editor.setDecorations(runningType!, [new vscode.Range(0, 0, 0, 0)]);
}

export function setSuccess(uri: vscode.Uri, durationMs: number) {
  const editor = findEditor(uri);
  if (!editor) return;
  clearAll(editor);
  const seconds = (durationMs / 1000).toFixed(2);
  const type = vscode.window.createTextEditorDecorationType({
    after: { contentText: ` ✔ ${seconds}s`, color: new vscode.ThemeColor("terminal.ansiGreen") },
    rangeBehavior: vscode.DecorationRangeBehavior.ClosedClosed,
  });
  editor.setDecorations(type, [new vscode.Range(0, 0, 0, 0)]);
  // Note: we leak this decoration type until the editor closes. Acceptable MVP tradeoff —
  // the per-run duration makes reusing a single type impossible without contentText templating.
}

export function setError(uri: vscode.Uri) {
  const editor = findEditor(uri);
  if (!editor) return;
  clearAll(editor);
  editor.setDecorations(errorType!, [new vscode.Range(0, 0, 0, 0)]);
}

export function dispose() {
  runningType?.dispose();
  successType?.dispose();
  errorType?.dispose();
  runningType = undefined;
  successType = undefined;
  errorType = undefined;
}
