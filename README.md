<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-logo-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-logo-light.png">
    <img src="assets/freefall-logo-light.png" alt="Freefall" width="320">
  </picture>
</h1>

<p align="center">
  <a href="https://github.com/walidboulanouar/freefall/actions/workflows/ci.yml"><img src="https://github.com/walidboulanouar/freefall/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/macOS-14%2B-black?logo=apple" alt="macOS 14 or later">
</p>

<p align="center"><b>The #1 open-source alternative to OpenAI Skydive. Talk, it clicks.</b></p>

<p align="center">
  <img src="assets/freefall-hook-talk-small.gif" alt="Freefall in motion: you say what you want, and the Freefall companion flies to the right spot on screen and does it." width="420">
</p>

Freefall is a voice and screen agent for macOS that works with any model: OpenAI, Anthropic, Google Gemini, OpenRouter or a model running on your own machine. It streams your screen and your voice, starts acting while you are still talking, and hands quick judgments to a fast decision model so the big model only plans.

## Try it in 60 seconds

You need macOS 14 or later, the Command Line Tools (`xcode-select --install`, no Xcode) and Python 3.11+ or [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/walidboulanouar/freefall && cd freefall
make app                      # Python brain in .venv + Freefall.app, one command
open app/build/Freefall.app
```

The app starts its own brain. Onboarding asks for three permissions, lets you pick a model and paste its key (saved in your login Keychain), then runs a **dry run**: Freefall plans steps on your real screen and shows where it would act, and clicks nothing. No key yet? Pick **Demo**, a scripted model that needs no key and no network.

Terminal only, no app:

```bash
make demo                     # scripted dry run, no key needed
make doctor                   # what is missing, and how to fix it, in plain words
```

## How it works

<p align="center">
  <img src="assets/freefall-feature-how-it-works.png" alt="How Freefall works: the screen stream and voice feed a planner model that writes one command per line, a fast decision model answers quick questions, each line passes a safety gate and goes to the executor on your Mac, and fresh frames flow back. Esc twice stops everything; touching the mouse or keyboard pauses it.">
</p>

```mermaid
flowchart LR
    S[Screen stream<br/>change-gated, timestamped] --> P
    V[Voice<br/>partial transcripts] --> D
    D{Decision model<br/>for me? done? risky?} --> P
    P[Planner model<br/>one command per line] -->|each line as it is written| G
    D --> G
    G[Safety gate<br/>rules, risk, confirmation] --> E[Executor<br/>mouse and keyboard]
    E --> M[Your Mac]
    M -->|fresh frames| S
    U[You: Esc twice,<br/>mouse or keyboard] -.->|stop or pause| E
```

## Features

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-readme-hero-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-readme-hero-light.png">
    <img src="assets/freefall-readme-hero-light.png" alt="Talk, it clicks. A spoken request, &quot;Find Jev in Directory&quot;, and the Freefall cursor moving to the search field of a contacts app on a Mac.">
  </picture>
</p>

- **Native macOS app.** A menu-bar app with push to talk (hold ⌃Space), an on-screen companion that shows where it is about to act, and three input modes: Dry-run, Background (works inside another app while your pointer stays put) and Drive. See [The macOS app](#the-macos-app).
- **Any model.** One `vendor:model` string picks the planner: OpenAI, Anthropic, Gemini, OpenRouter, Ollama, LM Studio, vLLM or any OpenAI-compatible server. No vendor SDKs; every adapter is a thin HTTP client.
- **Continuous screen.** ScreenCaptureKit capture that only sends changed frames, downscaled and timestamped. Retina and multi-display aware. Hide any app from capture with `--exclude-app <bundle id>`.
- **Voice in.** Live microphone or a WAV file. Partial transcripts are checked while you speak, and the agent starts as soon as the request is complete.
- **Commands run as they stream.** The planner writes one command per line (`click`, `type`, `press`, `drag`, `scroll`, ...) and each line runs the moment it is complete.
- **Fast decision model.** Bounded questions (is this speech for me, is the step done, is this action risky, is the plan stale) go to a typed decision backend: OpenAI Decisions, structured output from any provider, TypeSafe, or an offline heuristic.
- **Realtime and computer-use models.** OpenAI Realtime, Gemini Live and Gemini Computer Use are supported providers.
- **Live mode (preview).** An always-on voice and screen session: one realtime model hears you, watches the screen and acts through tools while you talk. See [Live mode](#live-mode-preview).
- **Six clocks.** Every action logs observation, transport, inference, dispatch, app response and feedback time to local JSONL. `freefall replay` prints the table; `freefall bench` measures capture and provider latency.
- **MCP server.** `freefall mcp` lets other agents (Claude Code, Codex, Cursor) watch the screen, start tasks and send commands through the same safety gate. See [Use it from other agents](#use-it-from-other-agents-mcp).
- **Brain server.** `freefall serve` runs the planner, decision model, safety gate and task list behind a local WebSocket. The macOS app streams frames and audio to it.
- **Safe by default.** Dry-run unless you pass `--live`. See [Safety](#safety).

## Command line

`make app` (or `make brain-only` to skip the app) puts the `freefall` command in `.venv`. To install by hand instead:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"            # add ,voice for the microphone: ".[dev,voice]"
```

Grant Screen Recording, Accessibility and Input Monitoring to the terminal you run it from, then check your setup. `doctor` shows permissions, which API keys it can see (names only, never values) and which models answer, then lists what to fix in plain words, with the exact System Settings page to open:

```bash
freefall doctor
```

Dry run on your real screen. It prints the commands and the OS events they would cause, and injects nothing:

```bash
export OPENROUTER_API_KEY=...       # and OPENAI_API_KEY for the decision model
freefall run --dry-run --text "search for Jev in the browser" \
  --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

When the dry run looks right, go live. Freefall asks you to confirm first. Press **Esc twice** within one second to stop everything; touching the mouse or keyboard pauses the agent.

```bash
freefall run --live --text "search for Jev in the browser" \
  --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

Talk instead of typing:

```bash
freefall run --voice --provider gemini:gemini-3.1-flash-lite           # microphone
freefall run --voice-file hello.wav --provider gemini:gemini-3.1-flash-lite
freefall replay runs/                                                  # timing table of the last run
```

## Live mode (preview)

Live mode keeps one realtime multimodal model connected: it hears you continuously, sees the screen as it changes (about one frame per second while you talk, fewer when idle) and acts through tool calls while you are still speaking. It is separate from the `--live` flag, which only turns off dry-run.

- **Tools.** `act` runs command lines, `find` resolves a described target from the target app's accessibility tree first and falls back to a grounding model, `check` asks the decision model whether something is done, `say` shows text in the speech bubble, and `task` hands longer multi-step work to the regular planner.
- **Same safety.** Every action goes through the same gate as the rest of Freefall: risk check, confirmation for sends and deletes, dry-run, Background and Drive modes, and Esc twice. Raw coordinates are only accepted near something `find` returned.
- **Privacy.** With a target app set, only that app is captured and read: accessibility lookups read the target app only, password field values are never read, and anything outside the target app's windows is masked out of the frames.
- **Providers.** `live_provider` in `freefall.toml`: `gemini-live:<model>` (default) or `openai-realtime:<model>`. `qwen:<model>` (Qwen Omni realtime) is experimental and untested: the CLI can use it, the app never offers it. `fake:fixture` runs offline for tests.

Turn it on with **Live** in the app's popover, or headless with `app/build/freefall-client connect --target-app FixtureApp --mode background --live`. `freefall bench live` compares Live mode with the planner loop on `FixtureApp`.

Live mode is a preview. Results with real models are still being measured, and the OpenAI Realtime backend has not been run against the live API yet.

## The macOS app

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/freefall-app-popover-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="assets/freefall-app-popover-light.png">
    <img src="assets/freefall-app-popover-light.png" alt="The Freefall menu-bar popover: a field to ask Freefall to do something with a Control-Space hint, the Dry-run, Background and Drive mode switch, and a running task, Search for Jev, with its finished steps, a Press Search step waiting 3 seconds, and a Stop button." width="360">
  </picture>
  <img src="assets/freefall-app-onboarding-light.png" alt="Freefall onboarding, step 4 of 6: Pick a model, with a provider menu, the model name, a field to paste the key into the Keychain, and a link to use the Demo model instead." width="440">
</p>

Freefall for Mac is a menu-bar app in `app/` (Swift, macOS 14 or later). It captures the screen, streams it with your voice to the Freefall brain, and runs the brain's commands. Build it with the Command Line Tools; Xcode is not needed.

```bash
make app                             # .venv brain + app/build/Freefall.app, ad-hoc signed
make app-debug                       # same with a faster debug build
```

When nothing answers at the brain URL (`ws://127.0.0.1:8765/v1/session` by default), the app starts the brain from this folder's `.venv` (or with `uv run`) using the model you picked, and stops it when you quit. API keys you paste in onboarding or Settings are stored in your login Keychain and handed only to that brain process, never written to files. If something is missing, the popover says what to run. The brain's log is `~/Library/Logs/Freefall/brain.log`.

To run the brain yourself (another port, a remote machine, your own keys from the environment), start it first and the app uses it as is, or turn off "Start the brain automatically" in Settings:

```bash
freefall serve --provider openrouter:anthropic/claude-haiku-5.5 --decider openai:gpt-6-luna
```

Hold ⌃Space to talk, or type in the popover.

**Permissions.** Onboarding walks you through each one and opens the right System Settings page.

| Permission | Why |
|---|---|
| Screen Recording | frames for the model |
| Accessibility | pressing buttons, focusing fields and inserting text; posting input; noticing when you touch the mouse or keyboard |
| Microphone | push to talk, open only while ⌃Space is held |
| Input Monitoring | only if macOS refuses the listen-only input tap without it |

**Three modes.** Pick one in the popover.

<p align="center">
  <img src="assets/freefall-feature-modes.png" alt="Three modes. Dry-run shows what it would do and clicks nothing. Background works inside the target app and your pointer never moves. Drive uses your real mouse and keyboard, and you move to take over. Esc twice stops everything.">
</p>

| Mode | What it does | Your pointer | When you touch the mouse or keyboard |
|---|---|---|---|
| Dry-run | Plans the input and shows the companion at the target. Posts nothing. | untouched | the current command stops |
| Background (app default) | Acts inside the target app through Accessibility (press, focus, insert text), else sends input to that app only. Another app can stay in front. | never moves | nothing: keep working in other apps |
| Drive | Uses the real mouse and keyboard, like a person. Needs "Allow Drive mode" in Settings. | moves | you take over: the command stops and held keys and buttons are released |

In every mode, **Esc twice** within one second stops everything. Actions that need your confirmation show a countdown pill with Cancel and Now:

<p align="center">
  <img src="assets/freefall-app-confirm-light.png" alt="A confirmation pill over a Directory window: Press Search in 30 seconds, with Cancel and Now buttons, while the paused Freefall companion waits on the Search button." width="600">
</p>

The companion shows what Freefall is doing at a glance:

<p align="center">
  <img src="assets/freefall-app-states-dark.png" alt="The Freefall companion in seven states: Idle follows your cursor, Listening shows rings that follow your voice, Thinking shimmers, Working flies and leaves a trail, Paused is amber and still, Error shakes once with a plain message, Done has landed and verified.">
</p>

Background mode is tested end to end against `FixtureApp`, a small test app in the package: Freefall typed into its search field and pressed Search, the result label read back "Results for Jev" through Accessibility, and the frontmost app stayed the same.

For scripts and CI there is a headless client with the same stack and no UI:

```bash
app/build/freefall-client doctor           # permissions, displays, keyboard layout
app/build/freefall-client connect --brain ws://127.0.0.1:8765 --mode background --target-app FixtureApp
```

Swift tests run offline (no capture, no microphone, no posted input; one test starts the brain from `.venv` on a free local port when it exists):

```bash
cd app && ./scripts/test.sh                # use this rather than plain `swift test` with only the Command Line Tools
```

## Use it from other agents (MCP)

`freefall mcp` serves MCP over stdio. For HTTP, set `FREEFALL_MCP_TOKEN` to a random secret generated with `openssl rand -hex 32`, start `freefall mcp --http 127.0.0.1:8766`, and send `Authorization: Bearer <token>` on every request to `http://127.0.0.1:8766/mcp`. Put your provider keys in the environment the server starts in. If a client cannot find `freefall`, use the full path from `command -v freefall`.

Claude Code:

```bash
claude mcp add freefall -- freefall mcp
```

Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.freefall]
command = "freefall"
args = ["mcp"]
```

Cursor (`.cursor/mcp.json`):

```json
{ "mcpServers": { "freefall": { "command": "freefall", "args": ["mcp"] } } }
```

Tools:

| Tool | What it does |
|---|---|
| `freefall_observe` | Latest screen frame plus label, mode and tasks |
| `freefall_run_task` | Start a task (`text`, `mode`, optional `provider` and `decider`); returns a task id |
| `freefall_task_status`, `freefall_tasks` | Follow one task or list them |
| `freefall_act` | Send command lines, validated and passed through the safety gate |
| `freefall_decide` | Ask the decision model typed questions about the current frame |
| `freefall_point` | Hand one mouse step (`Click the "Apply" button`) to the optional pointer lane |
| `freefall_stop` | Stop the planner and cancel pending commands |
| `freefall_set_mode` | Switch between `dry-run`, `background` and `drive` while idle |

Run `freefall serve` with the app connected and the MCP server drives the app through the same brain. With no app connected, it captures the screen itself and runs in dry-run only.

## Use any model

| Provider string | Uses |
|---|---|
| `openai:<model>` | OpenAI Responses API, streamed |
| `openai-realtime:<model>` | OpenAI Realtime over WebSocket |
| `anthropic:<model>` | Anthropic Messages API, streamed |
| `gemini:<model>` | Google Gemini, streamed |
| `gemini-live:<model>` | Gemini Live API (audio and frames in) |
| `gemini-computer-use:<model>` | Gemini Computer Use, actions converted to commands |
| `openrouter:<model id>` | any model on OpenRouter, e.g. `openrouter:anthropic/claude-haiku-5.5` |
| `ollama:<model>`, `lmstudio:<model>`, `vllm:<model>`, `openai-compatible:<model>` | local or self-hosted servers |

Decision models (`--decider`): `openai:gpt-6-luna` (OpenAI Decisions API), `structured:<provider string>` (JSON answers from any provider above), `jev` (TypeSafe), `local` (offline heuristics, used when no key is set).

Keys are read from environment variables (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, ...) at call time and never written to disk. Use another variable name with `--key-env anthropic=MY_CLAUDE_KEY`. See `.env.example`.

Pointer lane (optional): with `FREEFALL_POINTER=dexter` and `FREEFALL_DEXTER_URL=ws://host:port/ws` pointing at a running Dexter-1 server, the planner can write `point "Click the \"Apply\" button"` and a small pointer model finds the target. The clicks, scrolls and drags it returns go through the same safety gate and modes. It only sees frames of the one app the client targets. On an M1 Pro (MLX) a step takes about 0.95 s; a 4090-class GPU is built for about 0.13 s. `freefall doctor` checks the connection. The instruction text and the app's frames go to that server: for a remote one use `wss://` or an SSH tunnel and set `DEXTER_SERVER_KEY` (server) and `FREEFALL_DEXTER_KEY` (Freefall); `ws://` to another host is refused unless `FREEFALL_DEXTER_ALLOW_CLEARTEXT=1`.

## Why it feels fast

- **Continuous screen, not screenshot turns.** Frames stream in as the screen changes, so the planner always sees a recent picture without waiting for a capture step.
- **Commands dispatched line by line.** The first click runs while the model is still writing the second line.
- **Quick judgments on a decision model.** Yes/no and pick-one questions go to a model built for them instead of the planner. On one screenshot, five typed judgments took 736 ms on the OpenAI Decisions API versus 2,619 ms to first text on the Responses API (single run, not a benchmark).
- **Risk checks overlap with streaming.** Each command is assessed as soon as its line arrives, so safety does not wait for the whole reply.

## Freefall compared

<p align="center">
  <img src="assets/freefall-feature-compare.png" alt="Freefall compared with the two products in the table below on open source, models, platforms and price. Freefall: MIT, any model, macOS, free apart from your model usage.">
</p>

| | Freefall | OpenAI Skydive | HeyClicky |
|---|---|---|---|
| Open source | Yes, MIT | No | No (an old MIT snapshot exists) |
| Models | Any: OpenAI, Anthropic, Gemini, OpenRouter, local | OpenAI only | Chosen by the vendor |
| Platforms | macOS | macOS | macOS and Windows |
| Price | Free, you pay your model usage | ChatGPT Pro, from $100 a month | Free tier, $20 and $100 plans |

Details for other products as of December 2026.

## Command grammar

```
move X Y            click X Y [left|right|middle] [xN]     double X Y
drag X1 Y1 X2 Y2    scroll X Y DX DY                        type "text"
press KEY[+KEY]     hold KEY | release KEY                  wait MS
hold mouse [left|right|middle] | release mouse
inspect X Y W H     say "short spoken reply"                done "summary"
task add "..." | task activate ID | task done ID | note "..."
point "Click the \"Apply\" button"   (pointer lane, when configured)
```

Coordinates are screenshot pixels; the executor maps them to screen points.

## Safety

Freefall can see your screen and, in live mode, use your mouse and keyboard. It is built so you stay in charge:

- **Dry-run is the CLI default.** Nothing is injected unless you pass `--live` and confirm. In the app you pick the mode, and Drive mode needs its own opt-in in Settings.
- **Esc twice stops everything.** Press it twice within one second; held keys are released. `--live` refuses to start if it cannot listen for this.
- **Your input wins.** In the CLI and in the app's Drive and Dry-run modes, moving the mouse or typing stops the agent. In Background mode you keep working in other apps while it acts, and Esc twice still stops it.
- **Confirmation before irreversible actions.** Sending, deleting, buying and similar actions need your confirmation in live mode.
- **No telemetry.** Timing logs stay on your machine under `runs/`. Screenshots go only to the model providers you choose; use a local model if that is not acceptable.
- **MCP stays local.** HTTP binds to `127.0.0.1` and requires a bearer token. Anyone with the token can use the same brain and see screen images. Share it only with trusted clients.

Report vulnerabilities privately; see [SECURITY.md](SECURITY.md).

## FAQ

**Do I need an API key?** Not to try it: the Demo model is scripted and runs offline, and a local model through Ollama needs no key. For real work, one OpenRouter key gives you most models; OpenAI, Anthropic and Gemini keys work directly.

**Where do my keys go?** The app keeps them in your login Keychain and passes them to the brain it starts, as environment variables of that one process. The command line reads them from your environment. They are never written to files or logs.

**What leaves my Mac?** Screen frames, and your voice while you hold ⌃Space, go to the model provider you picked and nowhere else. There is no telemetry. Pick a local model if nothing should leave the machine.

**Will it take over my mouse?** Only in Drive mode, which you have to allow in Settings. Dry-run posts nothing, and Background acts inside the target app while your pointer stays put. Esc twice stops everything in every mode.

**Do I need Xcode?** No. The Command Line Tools build and test everything.

**The app says it cannot find its brain.** Run `make app` in the Freefall folder (it records where the brain lives), then click Retry. `make doctor` explains anything else that is missing.

**Windows or Linux?** Not yet. Freefall is macOS 14 or later.

## Roadmap

- Signed and notarized app downloads, so you do not need to build the app yourself.
- MCP server: more tools and remote brains.
- More providers and decision backends.
- Published latency benchmarks across models.

## Contributing

Pull requests are welcome. Tests run offline with no network and no real input. Read [CONTRIBUTING.md](CONTRIBUTING.md) for setup and the rules that keep this safe to run on people's machines.

```bash
make test                     # Python tests, then Swift tests (CI runs the same on macOS)
```

## License

MIT. See [LICENSE](LICENSE).

The optional pointer lane talks to [Dexter-1 0.8B](https://huggingface.co/SteelmanLabs/Dexter-1-0.8B) by Steelman Labs, whose model and [server code](https://github.com/Steelman-Labs/dexter) are licensed under Apache 2.0. Neither is bundled; you run the server yourself.

---

# 한국어 안내 (이 포크)

> 위의 영어 README는 원본 그대로입니다. 아래는 이 포크에서 추가한 한국어 안내입니다.

## 설치

필요한 것: **macOS 14 이상**, **Command Line Tools** (`xcode-select --install`, Xcode는 필요 없음), **Python 3.11 이상** (또는 [uv](https://docs.astral.sh/uv/)).

```bash
git clone <이 저장소> && cd freefall
make app          # Python 두뇌(.venv) + Freefall.app 을 한 번에 빌드 (app/build/Freefall.app)
make open         # 앱 실행
make doctor       # 권한·키·모델 점검 (고쳐야 할 것을 쉬운 말로 알려줌)
make demo         # 키 없이 안전한 드라이런(연습 실행)
```

## Gemini 키 설정

- **환경 변수**: 터미널에서 `export GEMINI_API_KEY="..."` (`GOOGLE_API_KEY`도 인식). 이 키 하나만 있으면 계획 모델, 위험·완료 판단 모델, 음성 인식까지 모두 Gemini로 동작합니다. 자세한 명령과 설명: [docs/gemini-only.md](docs/gemini-only.md)
- **앱 안에서**: 설정(Settings) > Models 에서 Provider를 Gemini로 고르고 키를 붙여넣기(Cmd+V) 후 Save. 키는 로그인 키체인에만 저장되고 파일에는 쓰이지 않습니다.
- `freefall doctor` 의 "Gemini-only check" 항목에서 어떤 부분이 Gemini로 돌아가는지 확인할 수 있습니다.

## macOS 권한

시스템 설정 > 개인정보 보호 및 보안 에서 켭니다. 터미널로 실행하면 그 터미널 앱에, 앱으로 실행하면 Freefall에 허용하세요.

| 권한 | 이유 |
| --- | --- |
| 화면 및 시스템 오디오 기록 (화면 기록) | 모델에게 보여줄 화면 프레임을 캡처하기 위해 |
| 손쉬운 사용 | 버튼 누르기, 입력창 포커스, 글자 입력, 마우스·키보드 개입 감지 |
| 입력 모니터링 | Esc 두 번(비상 정지)과 직접 조작 시 일시정지를 감지하기 위해 (필요한 경우에만) |
| 마이크 | 음성 입력(⌃Space 를 누르는 동안만 열림) |

## 안전 수칙

- **항상 드라이런 먼저.** 기본값이 드라이런이라 아무것도 실제로 입력하지 않습니다. 동작을 눈으로 확인한 뒤에만 Background/Drive(실제 입력) 모드를 쓰세요.
- **비상 정지: Esc 두 번.** 1초 안에 Esc를 두 번 누르면 모든 동작이 멈추고 눌린 키가 풀립니다.
- **일회용 Gemini 키를 쓰세요.** 언제든 폐기할 수 있는 별도 키를 만들고, 사용량 한도를 걸어 두세요.
- **캡처 제외 앱.** 비밀번호 관리자(1Password, 키체인 접근, 암호 앱, Bitwarden, Dashlane, LastPass, KeePassXC), 암호화폐 지갑, 일부 은행·결제 앱은 기본으로 화면 캡처에서 제외됩니다. 목록은 `~/Library/Application Support/Freefall/excluded_apps.json` 이며 설정 > Privacy 에서 편집하거나 `--exclude-app`, `--include-app`, `--no-default-excludes` 로 조정합니다. 목록은 완전하지 않으니 자신이 쓰는 앱을 직접 추가하세요. 브라우저 안의 은행 사이트는 앱이 아니므로 제외되지 **않습니다**.
- **비밀번호 관리자·은행 앱/사이트가 열려 있는 동안에는 사용하지 마세요.**
- **프롬프트 인젝션 주의.** 웹페이지·이메일·문서에 숨은 지시문을 모델이 따를 수 있습니다. 믿을 수 없는 내용을 보면서 Drive 모드를 쓰지 마세요. 위험한 동작(전송·삭제·결제)은 확인을 요구하지만 완벽하지 않습니다.
- **토큰 인증.** 두뇌(`127.0.0.1:8765` WebSocket, MCP, 제어 소켓)는 실행할 때마다 새로 만든 랜덤 토큰이 있어야만 접속됩니다. 토큰은 본인만 읽을 수 있는 파일(권한 0600)로 공유되고 종료 시 삭제됩니다. 자세한 프로토콜은 [SECURITY.md](SECURITY.md) 를 보세요.

## 이 포크의 변경점

> **정직한 표시:** Swift(앱) 변경은 리눅스에서 작성되어 **빌드도, 실행도, 테스트도 해 보지 않았습니다.** 작성자가 확인한 것은 Python 쪽 테스트(pytest)뿐입니다. macOS에서 `make test` 와 직접 실행으로 꼭 확인하세요.

1. **로컬 서버 토큰 인증** — WebSocket·MCP(HTTP)·제어 소켓 모두 실행마다 새로 만든 `secrets.token_urlsafe(32)` 토큰 필요, 0600 파일로 공유, 종료 시 삭제, 상수 시간 비교, 브라우저 Origin 검사 유지. (Python: `src/freefall/auth.py`, `server/`, `mcp/` — 테스트 있음 / Swift: `BrainToken.swift`, `BrainConnection.swift`, `BrainProcess.swift` — **미빌드·미테스트**)
2. **붙여넣기(Cmd+V) 버그 수정** — 원인: 메뉴 막대 앱(accessory)에 편집 메뉴가 없어 Cmd+V/C/X/A/Z 단축키가 전달되지 않음. 표준 Edit 메뉴와 창 단위 단축키 처리를 추가. (`EditMenu.swift`, `main.swift` — **미빌드·미테스트**. 보안 입력창은 AppKit 정책상 복사/잘라내기가 막혀 있고 붙여넣기·전체선택·실행취소만 동작합니다.)
3. **기본 캡처 제외 목록** — 비밀번호 관리자·지갑·은행 앱 기본 제외, 편집 가능한 `excluded_apps.json`, `--exclude-app` / `--include-app` / `--no-default-excludes`, 설정 화면의 목록 편집, `mss` 폴백이 제외 목록을 무시하지 못하도록 차단. (Python: `src/freefall/excludes.py` — 테스트 있음 / Swift: `ExcludedApps.swift`, `Capture.swift`, `SettingsView.swift` — **미빌드·미테스트**)
4. **Gemini 전용 실행** — Gemini 판단(decider) 백엔드와 Gemini 음성 인식 추가, Gemini 키만 있으면 계획·판단·음성 인식이 자동으로 Gemini 기본값, `doctor` 에 상태 표시. [docs/gemini-only.md](docs/gemini-only.md) (목킹 테스트만 통과, 실제 Gemini API로는 시험하지 않음)
5. **문서** — SECURITY.md(토큰 프로토콜, 제외 앱, 프롬프트 인젝션), 이 한국어 섹션.

### 터미널로 바로 돌려보기

macOS에서 `돌려보기.command` 를 Finder에서 더블클릭하거나 터미널에서 `./돌려보기.command` 로 실행하세요. `.venv` 가 없으면 `scripts/install.sh --brain` 을 먼저 실행하고, 숫자 메뉴(점검·연습·데모·실제)로 안내합니다. Gemini 키는 환경변수 → `~/.freefall/gemini.key`(권한 600일 때만) → 숨김 입력 순서로 찾습니다.
Gemini 키는 환경변수에 없을 때만 숨김 입력으로 받으며 파일에 저장하지 않습니다. 키가 없으면 오프라인 데모 모델(`fake:demo`)로 동작합니다.
기본은 항상 연습 모드(dry-run)이고, 실제 모드는 "실제"를 입력해야만 시작됩니다. 멈추려면 Esc 를 두 번 누르세요.
메뉴 6번("목소리로 시키기")은 마이크에 대고 "다운로드 폴더 열어줘"처럼 말하는 방식이며, 항상 연습 모드(dry-run)로만 실행됩니다. Gemini 키가 필요하고, 마이크 오류가 나면 시스템 설정 > 개인정보 보호 및 보안 > 마이크 에서 '터미널'을 켜세요.
