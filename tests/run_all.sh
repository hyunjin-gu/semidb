#!/usr/bin/env bash
# 전체 시험: schema.sql → seed.sql 초기화 → run_spec_tests.py → check.sql. 출력 전체를 docs/results/ 에 저장한다.
#   사용: tests/run_all.sh
set -u -o pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
source .venv/bin/activate
mkdir -p docs/results
LOG="docs/results/$(date '+%Y%m%d_%H%M%S')_test_log.txt"
source tests/pg_env.sh || exit 1   # 접속 정보: .env / PG* 환경변수
PSQL=(psql -X -v ON_ERROR_STOP=1 -q)

{
  echo "== 실행 시각: $(date '+%Y-%m-%d %H:%M:%S %Z')"
  echo "== 1. 초기화 (schema.sql → seed.sql)"
  "${PSQL[@]}" -f sql/schema.sql && "${PSQL[@]}" -f sql/seed.sql || { echo "[FAIL] 초기화 실패"; exit 1; }
  echo "초기화 완료"
  echo; echo "== 2. run_spec_tests.py"
  python tests/run_spec_tests.py; echo "(종료 코드 $?)"
  echo; echo "== 3. check.sql"
  "${PSQL[@]}" -f sql/check.sql
} 2>&1 | tee "$LOG"
init_rc=${PIPESTATUS[0]}

# 요약 (로그에서 집계)
spec_line=$(grep -E '^합계 [0-9]+건' "$LOG" | tail -1)
spec_pass=$(sed -nE 's/.*통과 ([0-9]+),.*/\1/p' <<<"$spec_line"); spec_fail=$(sed -nE 's/.*실패 ([0-9]+).*/\1/p' <<<"$spec_line")
chk_pass=$(grep -cE '^ C[0-9]+ +\|.*\| OK ' "$LOG"); chk_fail=$(grep -cE '^ C[0-9]+ +\|.*\| FAIL ' "$LOG")
echo
echo "================ 요약 ================"
echo "명세 시험(run_spec_tests): 통과 ${spec_pass:-?} / 실패 ${spec_fail:-?}"
echo "정합성 점검(check.sql)   : 통과 ${chk_pass} / 실패 ${chk_fail}"
echo "로그: $LOG"
[ "$init_rc" = 0 ] && [ "${spec_fail:-1}" = 0 ] && [ "$chk_fail" = 0 ] && [ -n "$spec_pass" ] && [ "$chk_pass" -gt 0 ] \
  && { echo "[PASS] 전체 통과"; exit 0; } || { echo "[FAIL] 실패 항목 있음"; exit 1; }
