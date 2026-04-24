# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-04-16

### Added
- `pydaemon` Python CLI with subcommands: `run`, `serve`, `start`, `stop`, `status`, `info`, `trust`, `untrust`, `args`
- Python library API: `Client`, `Config`, `Server`, `serve_with_bootstrap`
- Neovim plugin (`packages/nvim`) — inlay hints, output split, lualine status, `:PyDaemon` dispatcher
- VSCode extension (`packages/vscode`) — CodeLens, output panel, status bar, activity bar sidebar with status/actions/configure sections
- `.pydaemon.json` project config: socket_path, daemon_cmd, daemon_cwd, python, args/args_options
- Upward-walk config discovery (nearest `.pydaemon.json` wins per project)
- Generic warm-Python daemon + pluggable `bootstrap()` hook for Django/FastAPI/etc.
- Dirty-buffer support via `--code-from-stdin` (runs unsaved editor content without touching disk)

### Security
- Unix socket created with `0o600` permissions (user-only)
- `.pydaemon.json` trust allowlist — `pydaemon serve` refuses to exec `daemon_cmd` from untrusted configs; `pydaemon trust` / `untrust` manage the list; SHA-256 pinning invalidates trust on edit

### Tests
- 34 tests: protocol round-trip, config discovery, python resolution, client/server integration, CLI smoke, trust lifecycle, socket permissions
