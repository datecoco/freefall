# Gemini only / Gemini 키 하나로 실행하기

Freefall can run end to end on a single Gemini API key: the planner, the decision models (danger judgment and task-completion judgment), speech-to-text for `--voice`, and Live mode. Nothing talks to OpenAI, TypeSafe or OpenRouter. All requests go to `generativelanguage.googleapis.com` with the `x-goog-api-key` header.

Freefall은 Gemini API 키 하나만으로 처음부터 끝까지 동작합니다. 계획 모델, 판단 모델(위험 판단·작업 완료 판단), 음성 인식(`--voice`), 라이브 모드까지 모두 Gemini를 쓰며 다른 업체로는 아무 요청도 보내지 않습니다.

## Setup / 설정

```bash
export GEMINI_API_KEY="..."        # GOOGLE_API_KEY also works / GOOGLE_API_KEY도 인식합니다
freefall doctor                    # shows which parts run on Gemini
freefall run --text "open the Downloads folder"            # dry run (default)
```

Use a disposable key (one you can revoke) and keep it out of files: set it in the shell or in the app (Settings > Models, saved to the macOS Keychain). 일회용(폐기 가능한) 키를 쓰고, 파일에 적지 마세요.

## What happens automatically / 자동 기본값

When `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) is set and the key a built-in default needs is missing, that part switches to Gemini:

| Part | Normal default | With only a Gemini key |
| --- | --- | --- |
| Planner `provider` | `openrouter:google/gemini-3.1-flash-lite` (needs `OPENROUTER_API_KEY`) | `gemini:gemini-3.1-flash-lite` |
| Decider `decider` (danger + completion) | `openai:gpt-6-luna` (needs `OPENAI_API_KEY`) | `gemini:gemini-3.1-flash-lite` |
| Speech-to-text `stt` | `openai:gpt-4o-mini-transcribe` | `gemini:gemini-3.1-flash-lite` |
| Live mode `live_provider`, grounder | `gemini-live:…`, `gemini-computer-use:…` | unchanged (already Gemini) |

Anything you set yourself (`--provider`, `--decider`, `--stt`, `freefall.toml`, `FREEFALL_PROVIDER` / `FREEFALL_DECIDER` / `FREEFALL_STT`) is never overridden. If you also have an OpenAI key, the OpenAI defaults stay.

## Explicit commands / 명시적 명령

```bash
export GEMINI_API_KEY="..."
freefall run --provider gemini:gemini-3.1-flash-lite \
             --decider  gemini:gemini-3.1-flash-lite \
             --stt      gemini:gemini-3.1-flash-lite \
             --text "open the Downloads folder"                # dry run

freefall serve --provider gemini:gemini-3.1-flash-lite \
               --decider  gemini:gemini-3.1-flash-lite         # brain for Freefall.app
```

`--decider gemini[:model]` makes one non-streaming `generateContent` call per batch of questions with JSON output on, and validates the answers the same way as every other decision backend. If the call fails or takes longer than `risk_timeout_s`, the safety gate falls back to the offline `local` heuristics. It never falls back to another vendor.

Freefall.app: pick **Gemini** under Settings > Models and paste the key (Cmd+V works). The app starts the brain with the key in its environment, so the same defaults apply.

## Check it / 확인

`freefall doctor` prints a "Gemini-only check" block, for example:

```
Gemini-only check:
  GEMINI_API_KEY found in $GEMINI_API_KEY; it is the only model key, so Gemini is the default
    planner                        gemini:gemini-3.1-flash-lite     Gemini, ok
    decider (danger + completion)  gemini:gemini-3.1-flash-lite     Gemini, ok
    speech-to-text                 gemini:gemini-3.1-flash-lite     Gemini, ok
    live voice                     gemini-live:gemini-4-live        Gemini, ok
```

`freefall doctor --ping` sends one tiny request per provider that has a key.

Model names change; if a model id is rejected, pass another one with `--provider`, `--decider` and `--stt`. These adapters are covered by mocked tests (no network); they have not been run against the live Gemini API by the author of this change.
