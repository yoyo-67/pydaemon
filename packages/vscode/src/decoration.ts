import * as vscode from "vscode";

let runningType: vscode.TextEditorDecorationType | undefined;
let errorType: vscode.TextEditorDecorationType | undefined;

// Per-URI dynamic success decoration (holds duration text — recreated per run)
const successTypes = new Map<string, vscode.TextEditorDecorationType>();

function init() {
  if (runningType) return;
  runningType = vscode.window.createTextEditorDecorationType({
    after: { contentText: " ⏳ running...", color: new vscode.ThemeColor("editorWarning.foreground") },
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

function disposeSuccess(key: string) {
  const existing = successTypes.get(key);
  if (existing) {
    existing.dispose();
    successTypes.delete(key);
  }
}

function clearAll(editor: vscode.TextEditor) {
  init();
  editor.setDecorations(runningType!, []);
  editor.setDecorations(errorType!, []);
  disposeSuccess(editor.document.uri.toString());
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
  successTypes.set(uri.toString(), type);
  editor.setDecorations(type, [new vscode.Range(0, 0, 0, 0)]);
}

export function setError(uri: vscode.Uri) {
  const editor = findEditor(uri);
  if (!editor) return;
  clearAll(editor);
  editor.setDecorations(errorType!, [new vscode.Range(0, 0, 0, 0)]);
}

export function dispose() {
  runningType?.dispose();
  errorType?.dispose();
  runningType = undefined;
  errorType = undefined;
  for (const t of successTypes.values()) t.dispose();
  successTypes.clear();
}
