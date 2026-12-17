#!/bin/bash
# Freefall 터미널 런처 (macOS). 더블클릭하거나 터미널에서 실행하세요.
# - API 키를 파일에 쓰거나 화면에 출력하지 않습니다 (이번 실행의 환경변수에만 보관).
# - 기본은 연습 모드(dry-run)입니다. 실제 모드는 "실제"를 입력해야만 시작됩니다.

# 더블클릭하면 현재 폴더가 홈일 수 있으므로, 이 스크립트가 있는 폴더로 이동
cd "$(dirname "$0")" || { echo "폴더로 이동하지 못했습니다."; exit 1; }
ROOT="$(pwd)"
PY="$ROOT/.venv/bin/python"

on_int() { echo; echo "중단했습니다. 안녕히 가세요."; exit 0; }
trap on_int INT

# 명령을 실행하고, Ctrl+C 는 해당 명령만 멈추게 한 뒤 메뉴로 돌아온다
run_cmd() {
  trap ':' INT
  "$@"
  local rc=$?
  trap on_int INT
  echo
  echo "(종료 코드: $rc) 메뉴로 돌아갑니다."
}

echo "=============================="
echo "  Freefall 돌려보기"
echo "=============================="

# 1) 설치 확인
if [ ! -x "$PY" ]; then
  echo "처음 실행이라 .venv 가 없습니다. 설치를 먼저 진행합니다 (scripts/install.sh --brain)."
  echo "몇 분 걸릴 수 있습니다."
  if ! sh "$ROOT/scripts/install.sh" --brain || [ ! -x "$PY" ]; then
    echo "설치에 실패했습니다. 위 오류 메시지를 확인해 주세요."
    exit 1
  fi
fi

# 저장된 키 파일(~/.freefall/gemini.key)에서 키를 읽어 GEMINI_API_KEY 로 export 한다.
# 파일이 없거나 비었거나 권한이 느슨하면 실패(return 1)하며, 값은 절대 출력하지 않는다.
load_saved_key() {
  local f="$HOME/.freefall/gemini.key" mode val
  [ -f "$f" ] || return 1
  mode="$(stat -f '%Lp' "$f" 2>/dev/null | head -n 1)"
  case "$mode" in [0-7][0-7][0-7]|[0-7][0-7][0-7][0-7]) ;; *) mode="$(stat -c '%a' "$f" 2>/dev/null)" ;; esac
  case "$mode" in
    ''|*[!0-7]*) echo "키 파일 권한을 확인하지 못해 사용하지 않습니다: $f"; return 1 ;;
  esac
  if [ "${mode: -2}" != "00" ]; then
    echo "경고: $f 권한이 $mode 로 다른 사용자도 읽을 수 있어 사용하지 않습니다."
    echo "      'chmod 600 $f' 로 고친 뒤 다시 실행하세요. 지금은 직접 입력받습니다."
    return 1
  fi
  val="$(cat "$f" 2>/dev/null)" || return 1
  val="${val#"${val%%[![:space:]]*}"}"   # 앞 공백 제거
  val="${val%"${val##*[![:space:]]}"}"   # 끝 줄바꿈/공백 제거
  [ -n "$val" ] || return 1
  export GEMINI_API_KEY="$val"
  return 0
}

# 2) Gemini 키 (환경변수 > ~/.freefall/gemini.key > 숨김 입력 순서, 이 스크립트는 키를 파일에 쓰지 않음)
HAVE_KEY=0
if [ -n "${GEMINI_API_KEY:-}" ] || [ -n "${GOOGLE_API_KEY:-}" ]; then
  HAVE_KEY=1
  echo "Gemini 키가 환경변수에 이미 있습니다. (값은 표시하지 않습니다)"
elif load_saved_key; then
  HAVE_KEY=1
  echo "저장된 Gemini 키를 불러왔습니다 (~/.freefall/gemini.key). (값은 표시하지 않습니다)"
else
  echo "Gemini API 키가 없습니다. 붙여넣기 하세요 (화면에 표시되지 않습니다)."
  echo "그냥 Enter 를 누르면 키 없이 오프라인 데모 모델로 진행합니다."
  printf "Gemini 키: "
  IFS= read -r -s KEY_IN
  echo
  if [ -n "$KEY_IN" ]; then
    export GEMINI_API_KEY="$KEY_IN"
    HAVE_KEY=1
    echo "키를 이번 실행 동안만 메모리에 보관합니다. 파일에 저장하지 않습니다."
  fi
  unset KEY_IN
fi

# 지시문을 받아 실행한다. $1 = dry | live
ask_and_run() {
  local mode="$1" text
  if [ "$mode" = live ] && [ "$HAVE_KEY" -ne 1 ]; then
    echo "Gemini 키가 없어 실제 모드는 실행하지 않습니다."
    return
  fi
  if [ "$HAVE_KEY" -eq 0 ]; then
    echo "키가 없어서 오프라인 데모 모델(fake:demo, --decider local)로 대신 실행합니다."
  fi
  printf "시킬 일을 한국어로 적어 주세요 (예: 다운로드 폴더 열어줘): "
  IFS= read -r text || { echo; return; }
  if [ -z "$text" ]; then echo "내용이 비어 있어 취소합니다."; return; fi

  local args=(run --text "$text")
  if [ "$HAVE_KEY" -eq 1 ]; then
    args+=(--provider gemini:gemini-3.1-flash-lite --decider gemini:gemini-3.1-flash-lite)
  else
    args+=(--provider fake:demo --decider local)
  fi
  if [ "$mode" = live ]; then args+=(--live); else args+=(--dry-run); fi
  run_cmd "$PY" -m freefall.cli "${args[@]}"
}

# 마이크 준비: sounddevice 확인/설치 후 마이크를 고른다. 결과는 MIC_ARGS 에 담는다.
# 실패하면 return 1 (시스템 오디오 설정은 바꾸지 않습니다).
MIC_ARGS=()
pick_mic() {
  if ! "$PY" -c 'import sounddevice' >/dev/null 2>&1; then
    echo
    echo "마이크를 쓰려면 'sounddevice' 라는 부품이 필요한데 아직 없습니다."
    echo "지금 설치해 봅니다. 잠시만 기다려 주세요..."
    if ! "$PY" -m pip install 'sounddevice==0.5.6' || ! "$PY" -c 'import sounddevice' >/dev/null 2>&1; then
      echo
      echo "설치에 실패했습니다. 인터넷 연결을 확인한 뒤 다시 시도해 주세요."
      echo "지금은 메뉴로 돌아갑니다."
      return 1
    fi
    echo "설치했습니다."
  fi
  # 입력 장치 확인 (시스템 설정은 바꾸지 않습니다)
  local info
  info="$("$PY" - <<'PYEOF' 2>/dev/null
import sounddevice as sd
d = sd.query_devices()
try:
    i = int(sd.default.device[0])
except Exception:
    i = -1
print("DEFAULT\t" + (d[i]["name"] if 0 <= i < len(d) else ""))
for n, x in enumerate(d):
    if x.get("max_input_channels", 0) > 0:
        print("%d\t%s" % (n, x["name"]))
PYEOF
)"
  local dflt
  dflt="$(printf '%s\n' "$info" | sed -n 's/^DEFAULT\t//p')"
  echo "지금 기본 마이크: ${dflt:-알 수 없음}"
  case "$dflt" in
    *[Hh][Ee][Aa][Dd][Ss][Ee][Tt]*|*[Bb]luetooth*|*WH-*|*WF-*|*AirPods*|*Buds*|*Headphone*|*헤드셋*)
      echo "※ 헤드셋 마이크가 소리를 못 받을 수 있어요. 말해도 반응이 없으면"
      echo "  아래 목록에서 'MacBook' 내장 마이크 번호를 골라 보세요."
      ;;
  esac
  echo
  echo "사용할 수 있는 마이크:"
  printf '%s\n' "$info" | grep -v '^DEFAULT' | awk -F'\t' '{printf "  %s) %s\n", $1, $2}'
  echo
  local mic_choice
  read -r -p "마이크 번호를 입력하세요 (그냥 Enter 면 기본 마이크): " mic_choice
  MIC_ARGS=()
  case "$mic_choice" in
    ""|*[!0-9]*) [ -n "$mic_choice" ] && echo "숫자가 아니라서 기본 마이크를 씁니다." ;;
    *) MIC_ARGS=(--mic-device "$mic_choice") ;;
  esac
  return 0
}

# 화면 기록 권한 확인 (CGPreflightScreenCaptureAccess). 꺼져 있으면 안내를 보여 주고 return 1.
# 확인할 수 없으면(결과 unknown) 통과시킵니다. 시스템 설정은 바꾸지 않습니다.
check_screen_permission() {
  local r
  r="$("$PY" - <<'PYEOF' 2>/dev/null
try:
    import Quartz
    print("ok" if Quartz.CGPreflightScreenCaptureAccess() else "denied")
except Exception:
    print("unknown")
PYEOF
)"
  if [ "$r" = "denied" ]; then
    echo
    echo "⚠ 터미널 앱에 '화면 기록' 권한이 없어서 화면을 볼 수 없습니다. 마이크 문제가 아닙니다."
    echo "  해결 순서:"
    echo "   1) 시스템 설정 > 개인정보 보호 및 보안 > 화면 및 시스템 오디오 녹음 을 엽니다."
    echo "   2) 목록에서 '터미널' 을 켭니다. (다른 터미널 앱을 쓰면 그 앱을 켭니다)"
    echo "   3) 터미널을 완전히 종료(Cmd+Q)한 뒤 다시 열고, 이 프로그램을 다시 실행합니다."
    return 1
  fi
  return 0
}

# 목소리로 시키기 (항상 연습 모드). 실제 모드로는 목소리를 쓰지 않습니다.
voice_run() {
  if [ "$HAVE_KEY" -ne 1 ]; then
    echo
    echo "목소리 모드는 Gemini 키가 필요합니다."
    echo "프로그램을 다시 시작해 Gemini 키를 입력한 뒤 사용하세요."
    return
  fi
  echo
  echo "【목소리로 시키기 - 연습 모드】"
  echo " - 마이크에 대고 \"다운로드 폴더 열어줘\" 처럼 말하면 됩니다."
  echo " - 연습 모드라서 실제로 클릭하거나 입력하지 않습니다."
  echo " - 멈추려면 Esc 를 1초 안에 두 번 누르거나, Ctrl+C 를 누르세요."
  echo
  pick_mic || return
  echo
  trap ':' INT
  "$PY" -m freefall.cli run --voice ${MIC_ARGS[@]+"${MIC_ARGS[@]}"} --provider gemini:gemini-3.1-flash-lite --decider gemini:gemini-3.1-flash-lite --dry-run
  local rc=$?
  trap on_int INT
  echo
  echo "(종료 코드: $rc) 메뉴로 돌아갑니다."
  if [ "$rc" -ne 0 ] && [ "$rc" -ne 130 ]; then
    echo
    echo "※ 마이크 문제일 수 있습니다. 이렇게 확인해 보세요:"
    echo "   1) 맥의 '시스템 설정' > '개인정보 보호 및 보안' > '마이크' 를 엽니다."
    echo "   2) 목록에서 '터미널' 을 켭니다. (다른 터미널 앱을 쓰면 그 앱을 켭니다)"
    echo "   3) 터미널을 완전히 종료했다가 다시 열고 한 번 더 시도합니다."
    echo "   마이크가 연결되어 있고 다른 앱이 쓰고 있지 않은지도 확인해 주세요."
  fi
}

# 실시간 음성 모드 (Gemini Live). $1 = dry | live. 실제 모드 확인은 호출하는 쪽에서 이미 받았습니다.
live_voice_run() {
  local mode="$1"
  if [ "$HAVE_KEY" -ne 1 ]; then
    echo
    echo "실시간 음성 모드는 Gemini 키가 필요합니다."
    echo "프로그램을 다시 시작해 Gemini 키를 입력한 뒤 사용하세요."
    return
  fi
  echo
  if [ "$mode" = live ]; then
    echo "【실시간 음성 - 실제 모드 ⚠】"
    echo " - 말하면 바로바로 반응하고, 진짜로 마우스와 키보드를 조작합니다."
  else
    echo "【실시간 음성 - 연습 모드】"
    echo " - 말하면 바로바로 반응합니다. 실행하려는 명령이 화면에 보이지만 실제로 클릭하지 않습니다."
  fi
  echo " - 마이크에 대고 \"다운로드 폴더 열어줘\" 처럼 편하게 말해 보세요. 끝까지 말하지 않아도 움직일 수 있어요."
  echo " - 내 화면이 Gemini 로 전송됩니다. 비밀번호나 은행 화면은 닫아 두세요."
  echo " - 멈추려면 Esc 를 1초 안에 두 번 누르거나, Ctrl+C 를 누르세요."
  echo
  check_screen_permission || return
  pick_mic || return
  local args=(live --live-provider gemini-live:gemini-4-live --decider gemini:gemini-3.1-flash-lite)
  args+=(${MIC_ARGS[@]+"${MIC_ARGS[@]}"})
  if [ "$mode" = live ]; then args+=(--live --yes-live); else args+=(--dry-run); fi
  echo
  trap ':' INT
  "$PY" -m freefall.cli "${args[@]}"
  local rc=$?
  trap on_int INT
  echo
  echo "(종료 코드: $rc) 메뉴로 돌아갑니다."
  if [ "$rc" -ne 0 ] && [ "$rc" -ne 130 ]; then
    echo
    echo "※ 가장 흔한 원인은 '화면 및 시스템 오디오 녹음' 권한(터미널)입니다. 마이크 문제가 아닐 수 있어요."
    echo "   시스템 설정 > 개인정보 보호 및 보안 에서 터미널에"
    echo "   '화면 및 시스템 오디오 녹음', '마이크', '입력 모니터링'(Esc 두 번 정지), '손쉬운 사용'(실제 모드) 권한이 있는지 확인하세요."
    echo "   세션 기록은 ~/.freefall/logs/ 에 있습니다."
    echo "   바꾼 뒤에는 터미널을 완전히 종료했다가 다시 열어야 합니다."
  fi
}

while true; do
  echo
  echo "------------------------------"
  echo " 1) 점검 (doctor)"
  echo " 2) 연습 모드로 시켜보기 (dry-run, 기본)"
  echo " 3) 키 없이 데모 연습"
  echo " 4) 실제 모드로 시켜보기 (--live)  ⚠ 진짜로 클릭/입력합니다"
  echo " 5) 끝내기"
  echo " 6) 목소리로 시키기 (연습 모드, 실제로 클릭하지 않음)"
  echo " 7) 실시간 음성 (연습 모드, 실제로 클릭하지 않음)"
  echo " 8) 실시간 음성 (실제 모드) ⚠ 진짜로 클릭/입력합니다"
  echo "------------------------------"
  printf "번호를 고르세요 [2]: "
  IFS= read -r choice || { echo; echo "입력이 끝나 종료합니다."; exit 0; }
  choice="${choice:-2}"

  case "$choice" in
    1) check_screen_permission; run_cmd "$PY" -m freefall.cli doctor ;;
    2) ask_and_run dry ;;
    3)
      echo "키 없이 오프라인 데모(fake:demo)를 연습 모드로 실행합니다. 네트워크 요청은 하지 않습니다."
      run_cmd "$PY" -m freefall.cli run --text "demo" --provider fake:demo --decider local --dry-run
      ;;
    4)
      if [ "$HAVE_KEY" -ne 1 ]; then
        echo
        echo "실제 모드는 Gemini 키가 있어야만 실행할 수 있습니다."
        echo "키 없이 실행하면 오프라인 데모 모델이 진짜로 클릭/입력을 보낼 수 있어 위험하므로 거부합니다."
        echo "프로그램을 다시 시작해 Gemini 키를 입력하거나, 연습 모드(2, 3번)를 사용하세요."
        continue
      fi
      echo
      echo "!!! 경고: 실제 모드입니다 !!!"
      echo "Freefall 이 진짜로 마우스와 키보드를 조작합니다. 되돌릴 수 없는 일이 생길 수 있습니다."
      echo "비밀번호 관리자·은행·결제 화면이 열려 있지 않은지 확인하세요."
      echo "멈추려면 Esc 를 두 번 누르세요."
      printf '계속하려면 "실제" 라고 입력하세요 (그 외 입력은 취소): '
      IFS= read -r confirm || { echo; continue; }
      if [ "$confirm" = "실제" ]; then
        ask_and_run live
      else
        echo "취소했습니다. 연습 모드로 돌아갑니다."
      fi
      ;;
    5|q|Q) echo "안녕히 가세요."; exit 0 ;;
    6) voice_run ;;
    7) live_voice_run dry ;;
    8)
      if [ "$HAVE_KEY" -ne 1 ]; then
        echo
        echo "실제 모드는 Gemini 키가 있어야만 실행할 수 있습니다."
        echo "프로그램을 다시 시작해 Gemini 키를 입력하거나, 연습 모드(7번)를 사용하세요."
        continue
      fi
      echo
      echo "!!! 경고: 실시간 음성 실제 모드입니다 !!!"
      echo "말하는 대로 Freefall 이 진짜로 마우스와 키보드를 조작합니다. 되돌릴 수 없는 일이 생길 수 있습니다."
      echo "비밀번호 관리자·은행·결제 화면이 열려 있지 않은지 확인하세요."
      echo "멈추려면 Esc 를 두 번 누르세요."
      printf '계속하려면 "실제" 라고 입력하세요 (그 외 입력은 취소): '
      IFS= read -r confirm || { echo; continue; }
      if [ "$confirm" = "실제" ]; then
        live_voice_run live
      else
        echo "취소했습니다. 연습 모드로 돌아갑니다."
      fi
      ;;
    *) echo "1~8 중에서 골라 주세요." ;;
  esac
done
