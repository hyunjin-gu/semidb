# psql·스크립트용 DB 접속 정보: 프로젝트 최상위 .env의 PG* 값 → 환경변수(이미 있으면 그대로).
# source 해서 쓴다:  source tests/pg_env.sh   (값은 출력하지 않는다)
# PGHOST·PGPORT가 없으면 127.0.0.1:5433. PGUSER·PGDATABASE가 없으면 무엇을 설정할지 알리고 실패한다.
# 비밀번호는 PGPASSWORD(있으면) 또는 ~/.pgpass를 libpq가 쓴다.
_pg_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [ -f "$_pg_root/.env" ]; then
  while IFS= read -r _pg_line; do
    _pg_line="${_pg_line#export }"
    _pg_key="${_pg_line%%=*}"; _pg_val="${_pg_line#*=}"
    _pg_val="${_pg_val#"${_pg_val%%[![:space:]]*}"}"; _pg_val="${_pg_val%"${_pg_val##*[![:space:]]}"}"
    case "$_pg_val" in \"*\") _pg_val="${_pg_val:1:-1}" ;; \'*\') _pg_val="${_pg_val:1:-1}" ;; esac
    if [ -z "${!_pg_key:-}" ] && [ -n "$_pg_val" ]; then export "$_pg_key=$_pg_val"; fi
  done < <(grep -E '^(export[[:space:]]+)?PG(HOST|PORT|USER|DATABASE|PASSWORD)=' "$_pg_root/.env")
fi
export PGHOST="${PGHOST:-127.0.0.1}" PGPORT="${PGPORT:-5433}"
unset _pg_root _pg_line _pg_key _pg_val
if [ -z "${PGUSER:-}" ] || [ -z "${PGDATABASE:-}" ]; then
  echo "DB 접속 정보가 없습니다: PGUSER, PGDATABASE를 .env(.env.example 참고) 또는 환경변수로 설정하세요." >&2
  return 1 2>/dev/null || exit 1
fi
export PGUSER PGDATABASE
