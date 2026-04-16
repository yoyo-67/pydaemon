export interface RunResult {
  ok: boolean;
  script: string;
  output: string;
  error: string | null;
  duration_ms: number;
  used_daemon: boolean;
  python: string;
}

export interface InfoResult {
  config_file: string | null;
  socket_path: string;
  daemon_cmd: string | null;
  daemon_cwd: string | null;
  args: string | null;
  args_options: Record<string, string>;
  python: string | null;
  python_resolved: string;
  socket_running: boolean;
}

export interface StatusResult {
  running: boolean;
  socket: string;
  pid: number | null;
}
