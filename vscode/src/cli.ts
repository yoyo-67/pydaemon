import { spawn } from "node:child_process";
import * as vscode from "vscode";

export interface CliResult {
  exitCode: number;
  stdout: string;
  stderr: string;
}

export interface CliOptions {
  cwd?: string;
  stdin?: string;
  timeoutMs?: number;
}

function cliPath(): string {
  return vscode.workspace.getConfiguration("pydaemon").get<string>("cliPath") || "pydaemon";
}

export async function runCli(args: string[], opts: CliOptions = {}): Promise<CliResult> {
  const timeoutMs = opts.timeoutMs ?? vscode.workspace.getConfiguration("pydaemon").get<number>("runTimeoutMs") ?? 60000;

  return new Promise((resolve, reject) => {
    const child = spawn(cliPath(), args, { cwd: opts.cwd });
    let stdout = "";
    let stderr = "";

    const timer = setTimeout(() => {
      child.kill("SIGTERM");
      reject(new Error(`pydaemon timed out after ${timeoutMs}ms`));
    }, timeoutMs);

    child.stdout.on("data", (d) => { stdout += d.toString(); });
    child.stderr.on("data", (d) => { stderr += d.toString(); });
    child.on("error", (err) => { clearTimeout(timer); reject(err); });
    child.on("close", (code) => {
      clearTimeout(timer);
      resolve({ exitCode: code ?? -1, stdout, stderr });
    });

    if (opts.stdin !== undefined) {
      child.stdin.write(opts.stdin);
      child.stdin.end();
    } else {
      child.stdin.end();
    }
  });
}

export async function runCliJson<T>(args: string[], opts: CliOptions = {}): Promise<T> {
  const { exitCode, stdout, stderr } = await runCli(args, opts);
  if (exitCode !== 0 && !stdout) {
    throw new Error(`pydaemon exit ${exitCode}: ${stderr}`);
  }
  try {
    return JSON.parse(stdout) as T;
  } catch (e) {
    throw new Error(`pydaemon: invalid JSON output\n${stdout}`);
  }
}
