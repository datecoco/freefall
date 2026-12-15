# Security

Freefall can see your screen and, in `--live` mode, control your mouse and keyboard. Treat it like any tool with those powers.

## Reporting a vulnerability

Please report privately to the maintainers (open a private security advisory on the repository once it is public). Do not open a public issue for vulnerabilities. We aim to reply within 7 days.

## What the project guarantees

- **Dry-run by default.** Nothing is injected unless you pass `--live` and confirm at the prompt.
- **Kill switch.** Esc twice within 1 s stops the run and releases held keys. Real mouse or keyboard input pauses the agent. `--live` refuses to start if the listen-only input tap cannot be installed.
- **Confirmation for irreversible actions.** Sends, deletes, purchases and similar actions need a terminal confirmation in live mode. See the Safety section of the README.
- **No remote telemetry.** Timing logs are local JSONL files under `runs/`. Nothing is sent anywhere except the model and decision providers you configure.
- **No keys on disk.** Keys are read from environment variables at call time. Config files only name the variable. Logs record variable names, never values. Provider error messages are reduced to the error text.
- **Pinned dependencies.** Exact versions in `pyproject.toml`.

## What you should know

- Screenshots of your screen are sent to the model provider you choose, and to the decision provider for risk and verification checks. Use a local server (`ollama:`, `lmstudio:`) if that is not acceptable.
- `runs/*.jsonl` contains the prompts, typed text and model output. Keep it private.
- Password managers, wallets and banking apps are excluded from capture by default (see below). Add your own with `--exclude-app <bundle id or name>`.
- Grant Screen Recording, Accessibility and Input Monitoring only to the terminal you run it from.

## Local access tokens

The brain listens on `127.0.0.1:8765` and on a unix control socket. Without authentication any process running as any user on the Mac could connect and drive it, so every local server requires a secret token.

- **Fresh per run.** `freefall serve` makes `secrets.token_urlsafe(32)` on every start. It is never reused, logged, or put on a command line or in an environment variable.
- **Shared by file.** The token is written once the port is bound to `brain-<port>.token` in a user-private state directory, created with `os.open(..., O_CREAT|O_EXCL, 0o600)` (so the file is never readable by others, not even briefly) and deleted when the brain exits, including on SIGTERM. The directory is created `0700` and the brain refuses one owned by another user.
  - macOS: `~/Library/Application Support/Freefall/run/`
  - Linux: `$XDG_STATE_HOME/freefall/` (`~/.local/state/freefall/`)
  - Overrides: `FREEFALL_STATE_DIR` (directory) or `FREEFALL_TOKEN_FILE` (the brain token file, used by the benchmark).
- **Clients** (the app, `freefall mcp`, `app/scripts/brain_ctl.py`) read the file at every connect and refuse a file that is not a regular file owned by the user with mode `0600`. They have no way to get the token except by reading that file, which only the same user can do.

Protocol:

| Server | How the client authenticates | Without it |
| --- | --- | --- |
| WebSocket `ws://127.0.0.1:8765/v1/session` | `Authorization: Bearer <token>` header on the HTTP upgrade request | `401 Unauthorized` before the handshake completes; no session code runs |
| Control socket `~/.freefall/control-<port>.sock` (MCP bridge, `brain_ctl.py`) | `"token": "<token>"` in the JSON request line | `{"error": "unauthorized"}` |
| MCP over HTTP `freefall mcp --http 127.0.0.1:8766` | `Authorization: Bearer <token>` | `401`. If `FREEFALL_MCP_TOKEN` is unset a fresh token is generated for the run and written to `mcp-<port>.token` (0600, removed on exit); if you set it, it must be 32+ printable characters |

Tokens are compared with `hmac.compare_digest`. The browser-origin check on the WebSocket stays: a request with a browser `Origin` is rejected with `403` even before the token is looked at, so a web page cannot use a leaked or guessed token either.

What this does not protect against: a process running as **you** can read the token file, exactly as it could read your Keychain-exported files or attach to your processes. It stops other users, sandboxed or lower-privilege processes, and browsers. The unix socket also still lives in `~/.freefall` (0700).

## Apps that are never captured

Frames can contain whatever is on screen, and they go to the model provider. By default these apps are hidden from capture (ScreenCaptureKit excludes their windows from the display):

- password managers: 1Password (all versions), Keychain Access, the macOS Passwords app, Bitwarden, Dashlane, LastPass, KeePassXC
- desktop crypto wallets: Exodus, Ledger Live, Trezor Suite, Coinbase Wallet, Electrum, Atomic Wallet, Trust Wallet, Phantom, Binance
- a few banking and payment apps by name

The list is `excluded_apps.json` (macOS: `~/Library/Application Support/Freefall/excluded_apps.json`, elsewhere `~/.config/freefall/`), created with these defaults on first run. Edit it, or use Settings > Privacy in the app. Entries are case-insensitive globs matched against the bundle id or the app name. Per run: `--exclude-app X` adds, `--include-app X` removes, `--no-default-excludes` drops the built-in list (entries you added yourself stay). `freefall doctor` prints the active list.

Limits, honestly: the defaults are best effort (some bundle ids were written from memory; names match more reliably), a banking *website* in a browser is not an app and is **not** hidden, and the `mss` fallback capture backend cannot hide apps, so `auto` refuses to fall back to it while an exclusion list is active. Do not run Freefall while password managers or banking sites are open and visible.

## Prompt injection

Anything on screen (web pages, emails, documents) is read by the model and can contain instructions aimed at it. Freefall treats screen text as evidence, not commands, and asks for confirmation on risky actions, but no model is immune. Use dry-run first, a disposable API key, and do not point it at untrusted content while sensitive apps are open.
