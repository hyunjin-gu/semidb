#!/usr/bin/env bash
# 장면 6 — 인덱스와 실행 계획 (대용량 시드: 예약·가동 이력 각 10만 행)
# QRY-16(사용자별 예약 조회), QRY-28(월별 통계)을 인덱스 DROP 전·후로 EXPLAIN (ANALYZE, BUFFERS) 비교.
# 화면에는 스캔 방식과 Execution Time 줄만 보인다. 끝나면 인덱스를 다시 만들고 reset.sh 로 원래 데이터로 되돌린다.
source "$(dirname "$0")/_lib.sh"
QF=sql/queries.sql
export PAGER=cat PSQL_PAGER=cat                      # psql 출력이 less 로 넘어가 멈추지 않게
export PGOPTIONS="-c timezone=Asia/Seoul -c max_parallel_workers_per_gather=0"   # 계획을 단순하게 비교

# 인덱스 정의는 schema.sql 과 같게 유지 (중간에 Ctrl+C 로 끝나도 종료 시 복구)
restore_indexes() {
  P -q -c "CREATE INDEX IF NOT EXISTS idx_reservation_user_start ON reservation (user_id, start_at DESC)" \
       -c "CREATE INDEX IF NOT EXISTS idx_operation_started_at ON operation_log (started_at)" >/dev/null 2>&1
}
finish() { trap - EXIT INT; echo; echo "인덱스 복구 후 reset.sh 로 원래 데이터 복원 중…"; restore_indexes; bash "$(dirname "$0")/reset.sh"; }
trap 'exit 130' INT
trap finish EXIT

# queries.sql 의 "-- @QRY-xx" 블록을 꺼내 $n 자리에 시연용 값을 넣는다 (SQL 원문은 queries.sql 하나만 사용)
qry() { awk -v id="$1" '$0 ~ "^-- @"id" "{f=1;next} /^-- @/{f=0} f' "$QF"; }
KIM=$(P -X -q -At -c "SELECT user_id FROM app_user WHERE login_id='op_kim'")   # 앱처럼 $2 는 값으로 전달
Q16=$(qry QRY-16 | sed -e "s/\$1/NULL/g" -e "s/\$2/${KIM}/g" \
      -e "s/\$3/NULL/g" -e "s/\$4/'2021-03-01'/g" -e "s/\$5/'2021-04-01'/g" -e "s/\$6/20/g" -e "s/\$7/0/g")
Q28=$(qry QRY-28 | sed -e "s/\$1/'2021-03-01'/g" -e "s/\$2/'2021-04-01'/g")

# EXPLAIN (ANALYZE, BUFFERS) 를 실행하고 스캔 방식·Execution Time 줄만 출력
plan_only() {
  P -X -q -At -c "EXPLAIN (ANALYZE, BUFFERS) ${1%;}" \
    | grep -E 'Scan on|Scan using|Execution Time' \
    | sed -E 's/ +\(cost=.*$//; s/^ +//; s/^-> +//; s/^/  /'
}
run16() { plan_only "$Q16"; }
run28() { plan_only "$Q28"; }

scene_title "장면 6. 인덱스와 실행 계획 (예약·가동 이력 각 10만 행)"
bash "$(dirname "$0")/reset.sh" >/dev/null
step "대용량 시드 삽입 (예약 100,000행 + 가동 이력 100,000행) 후 통계 갱신" \
     "P -q -f tests/seed_perf.sql >/dev/null && P -q -c 'ANALYZE reservation' -c 'ANALYZE operation_log' && P -At -c \"SELECT '예약 '||(SELECT count(*) FROM reservation)||'행, 가동 이력 '||(SELECT count(*) FROM operation_log)||'행'\"" \
     "psql -f tests/seed_perf.sql  →  ANALYZE  →  행 수 확인"

echo "${B}━ 질의 1. 사용자별 예약 조회 (QRY-16, op_kim, 2021-03)${R}"
step "[전] 인덱스 있음 (idx_reservation_user_start)" run16 "EXPLAIN (ANALYZE, BUFFERS) QRY-16 …  → 스캔 방식·Execution Time"
step "인덱스 DROP" "P -c 'DROP INDEX idx_reservation_user_start'" "drop index idx_reservation_user_start;"
step "[후] 인덱스 없음" run16 "EXPLAIN (ANALYZE, BUFFERS) QRY-16 …  → 스캔 방식·Execution Time"

echo "${B}━ 질의 2. 월별·장비 종류별 통계 (QRY-28, 2021-03)${R}"
step "[전] 인덱스 있음 (idx_operation_started_at)" run28 "EXPLAIN (ANALYZE, BUFFERS) QRY-28 …  → 스캔 방식·Execution Time"
step "인덱스 DROP" "P -c 'DROP INDEX idx_operation_started_at'" "drop index idx_operation_started_at;"
step "[후] 인덱스 없음" run28 "EXPLAIN (ANALYZE, BUFFERS) QRY-28 …  → 스캔 방식·Execution Time"

step "인덱스 다시 만들기" restore_indexes "CREATE INDEX idx_reservation_user_start …; CREATE INDEX idx_operation_started_at …;"
read -r -p "  [Enter] reset.sh 로 원래 데이터 복원 " _ </dev/tty
# 종료 시 finish 가 reset.sh 를 실행한다
