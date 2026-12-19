# 시연 공통 함수 (scene*.sh, reset.sh 가 source). 비밀번호는 화면에 출력하지 않는다.
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1      # 프로젝트 최상위
source .venv/bin/activate
# .env → 환경변수. tests/pg_env.sh와 같은 규칙: 이미 설정된 환경변수는 그대로 두고, .env에서 값이 빈 항목은 무시한다.
# (명령줄의 EQ_PASSWORD=… 가 .env의 빈 값에 덮이지 않는다.) 값은 화면에 출력하지 않는다.
if [ -f .env ]; then
  while IFS= read -r _env_line; do
    _env_line="${_env_line#export }"
    _env_key="${_env_line%%=*}"; _env_val="${_env_line#*=}"
    _env_val="${_env_val#"${_env_val%%[![:space:]]*}"}"; _env_val="${_env_val%"${_env_val##*[![:space:]]}"}"
    case "$_env_val" in
      \"*\") _env_val="${_env_val:1:-1}" ;;
      \'*\') _env_val="${_env_val:1:-1}" ;;
      *" #"*) _env_val="${_env_val%% #*}"; _env_val="${_env_val%"${_env_val##*[![:space:]]}"}" ;;
    esac
    if [ -z "${!_env_key:-}" ] && [ -n "$_env_val" ]; then export "$_env_key=$_env_val"; fi
  done < <(grep -E '^(export[[:space:]]+)?[A-Za-z_][A-Za-z0-9_]*[[:space:]]*=' .env | sed -E 's/^(export[[:space:]]+)?([A-Za-z0-9_]+)[[:space:]]*=/\2=/')
  unset _env_line _env_key _env_val
fi
source tests/pg_env.sh || exit 1    # DB 접속 정보: .env / PG* 환경변수 (값은 출력하지 않음)
P()   { psql -v ON_ERROR_STOP=1 "$@"; }
# 시연 계정으로 CLI 실행. 비밀번호(EQ_PASSWORD)가 없으면 무엇을 설정할지 알려 주고 실행하지 않는다.
app() {
  if [ -z "${EQ_PASSWORD:-}" ]; then
    echo "[ERROR] 시연 계정 비밀번호(EQ_PASSWORD)가 없습니다. .env에 EQ_PASSWORD=<README의 시연 계정 비밀번호>를 넣거나 명령 앞에 EQ_PASSWORD=… 를 붙이세요 (DB 비밀번호 아님)." >&2
    return 1
  fi
  python src/app.py "$@"
}

B=$'\e[1m'; C=$'\e[36m'; Y=$'\e[33m'; R=$'\e[0m'
scene_title() { clear; echo "${B}━━━ $1 ━━━${R}"; echo; }

reset_db() {
  P -q -f sql/schema.sql >/dev/null 2>&1 && P -q -f sql/seed.sql >/dev/null 2>&1 \
    || { echo "초기화 실패"; return 1; }
}

# step "설명" "실행할 명령" ["화면 표시용 명령"] — 설명·명령 출력 → Enter → 실행
step() {
  local shown="${3:-$2}"
  shown="${shown//app /python src/app.py }"; shown="${shown//P /psql }"
  echo "${B}▶ $1${R}"
  echo "${C}\$ ${shown}${R}"
  read -r -p "  [Enter] 실행 " _ </dev/tty
  eval "$2"
  echo
}
