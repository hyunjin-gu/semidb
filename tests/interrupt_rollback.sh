#!/usr/bin/env bash
# 쓰기 도중 중단(Ctrl-C = SIGINT)과 --fail-at 오류가 모두 ROLLBACK 되고 잠금이 풀리는지 확인한다.
#   사용: tests/interrupt_rollback.sh      환경변수: EQ_USER=op_kim CODE=ETCH-01 DAYS_AHEAD=31
set -u
set -m                                   # 백그라운드 작업이 SIGINT를 무시하지 않게 함(필수)
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
source .venv/bin/activate
export EQ_USER="${EQ_USER:-op_kim}" EQ_PASSWORD="${EQ_PASSWORD:-pass1234}"
CODE="${CODE:-ETCH-01}"; TAG="INT-$$"
FROM=$(TZ=Asia/Seoul date -d "+${DAYS_AHEAD:-31} days 03:00" '+%Y-%m-%d %H:%M')
TO=$(TZ=Asia/Seoul date -d "+${DAYS_AHEAD:-31} days 05:00" '+%Y-%m-%d %H:%M')
LOG="$(mktemp)"; trap 'rm -f "$LOG"' EXIT
source tests/pg_env.sh || exit 1   # 접속 정보: .env / PG* 환경변수
PSQL=(psql -X -Atq)
fail=0
check() { if [ "$2" = 1 ]; then echo "  [PASS] $1"; else echo "  [FAIL] $1"; fail=1; fi; }
rows()  { "${PSQL[@]}" -c "SELECT count(*) FROM reservation WHERE purpose = '$TAG'"; }
# 장비 행 잠금이 풀렸는지: 다른 세션에서 NOWAIT 로 잡아 본다 (잠겨 있으면 오류)
lock_free() { "${PSQL[@]}" -c "BEGIN; SELECT 1 FROM equipment WHERE equipment_code='$CODE' FOR UPDATE NOWAIT; ROLLBACK;" >/dev/null 2>&1 && echo 1 || echo 0; }

echo "== 1. 잠금을 쥔 채 대기 중 Ctrl-C (SIGINT)"
python src/app.py reserve create "$CODE" --from "$FROM" --to "$TO" --purpose "$TAG" --hold 30 > "$LOG" 2>&1 &
pid=$!
for _ in $(seq 1 50); do grep -q '^\[HOLD\]' "$LOG" && break; sleep 0.2; done
check "중단 전: 장비 행 잠금을 쥐고 있음"       "$([ "$(lock_free)" = 0 ] && echo 1 || echo 0)"
check "중단 전: 아직 COMMIT 안 됨(DB에 행 없음)" "$([ "$(rows)" = 0 ] && echo 1 || echo 0)"
kill -INT "$pid"; wait "$pid"; code=$?
cat "$LOG" | sed 's/^/    /'
check "[ABORT] 메시지 출력"                     "$(grep -q '^\[ABORT\] 사용자 중단 — ROLLBACK 완료, 변경 사항 없음' "$LOG" && echo 1 || echo 0)"
check "종료 코드 130 (실제 $code)"              "$([ "$code" = 130 ] && echo 1 || echo 0)"
check "중단 후: DB에 행 없음"                   "$([ "$(rows)" = 0 ] && echo 1 || echo 0)"
check "중단 후: 장비 행 잠금 해제"              "$(lock_free)"

echo "== 2. --fail-at insert (INSERT 직후 강제 예외)"
python src/app.py reserve create "$CODE" --from "$FROM" --to "$TO" --purpose "$TAG" --fail-at insert > "$LOG" 2>&1
code=$?; sed 's/^/    /' "$LOG"
check "[ERROR] … 변경 사항 없음(ROLLBACK) 출력"  "$(grep -q '^\[ERROR\].*변경 사항 없음(ROLLBACK)' "$LOG" && echo 1 || echo 0)"
check "종료 코드 1 (실제 $code)"                 "$([ "$code" = 1 ] && echo 1 || echo 0)"
check "DB에 행 없음"                             "$([ "$(rows)" = 0 ] && echo 1 || echo 0)"
check "장비 행 잠금 해제"                        "$(lock_free)"

"${PSQL[@]}" -c "DELETE FROM reservation WHERE purpose = '$TAG'" >/dev/null
[ "$fail" = 0 ] && echo "[PASS] 중단·오류 모두 ROLLBACK, 잠금 해제 확인" || { echo "[FAIL] 위 항목 확인"; exit 1; }
