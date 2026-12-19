#!/usr/bin/env bash
# 같은 장비·같은 시간대에 예약 N개를 동시에 신청 → 정확히 1건만 성공해야 한다 (BR-1, 장비 행 잠금 + EXCLUDE).
#   사용: tests/concurrent_reserve.sh [N=10]
#   환경변수: EQ_USERS="op_kim op_han"(자격 있는 계정, 순환 사용) CODE=ETCH-01 DAYS_AHEAD=30 HOLD=2 EQ_PASSWORD=pass1234
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
source .venv/bin/activate
N="${1:-10}"
CODE="${CODE:-ETCH-01}"
HOLD="${HOLD:-2}"                      # 첫 트랜잭션이 잠금을 쥐는 시간(나머지는 대기)
USERS=(${EQ_USERS:-op_kim})
export EQ_PASSWORD="${EQ_PASSWORD:-pass1234}"
TAG="CONC-$$"
FROM=$(TZ=Asia/Seoul date -d "+${DAYS_AHEAD:-30} days 03:00" '+%Y-%m-%d %H:%M')
TO=$(TZ=Asia/Seoul date -d "+${DAYS_AHEAD:-30} days 05:00" '+%Y-%m-%d %H:%M')
OUT="$(mktemp -d)"; trap 'rm -rf "$OUT"' EXIT
source tests/pg_env.sh || exit 1   # 접속 정보: .env / PG* 환경변수
PSQL=(psql -X -Atq -v ON_ERROR_STOP=1)

echo "== $CODE $FROM ~ $TO 에 $N개 동시 신청 (사용자: ${USERS[*]}, hold=${HOLD}s)"
for i in $(seq 1 "$N"); do
  u="${USERS[$(( (i-1) % ${#USERS[@]} ))]}"
  EQ_USER="$u" python src/app.py reserve create "$CODE" --from "$FROM" --to "$TO" \
      --purpose "$TAG" --hold "$HOLD" > "$OUT/$i.log" 2>&1 &
done
wait

ok=$(cat "$OUT"/*.log | grep -c '^\[OK\]')
err=$(cat "$OUT"/*.log | grep -c '^\[ERROR\]')
rows=$("${PSQL[@]}" -c "SELECT count(*) FROM reservation WHERE purpose = '$TAG'")
echo "성공 $ok, 실패 $err, DB에 저장된 행 $rows"
echo "-- 실패 사유 요약"; cat "$OUT"/*.log | grep '^\[ERROR\]' | sed 's/#[0-9]*/#n/g' | sort | uniq -c | sort -rn | head -5
cat "$OUT"/*.log | grep '^\[RETRY\]' | head -3

"${PSQL[@]}" -c "DELETE FROM reservation WHERE purpose = '$TAG'" >/dev/null   # 시험 행 정리

if [ "$ok" -eq 1 ] && [ "$rows" -eq 1 ] && [ $((ok + err)) -eq "$N" ]; then
  echo "[PASS] 동시 $N건 중 정확히 1건만 예약됨"
else
  echo "[FAIL] 기대: 성공 1·실패 $((N-1))·DB 1행 (슬롯에 기존 예약이 있거나 자격이 없으면 로그 확인)"; exit 1
fi
