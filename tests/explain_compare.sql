-- =====================================================================
-- 인덱스 전/후 EXPLAIN ANALYZE 비교  (먼저 tests/seed_perf.sql 실행)
--   psql -v ON_ERROR_STOP=1 -f tests/explain_compare.sql
-- "전": 트랜잭션 안에서 인덱스를 DROP → EXPLAIN → ROLLBACK (인덱스는 그대로 복구됨)
-- "후": 정상 상태에서 같은 질의를 EXPLAIN
-- 각 사례에서 Scan 방식, Buffers, Execution Time을 비교한다.
-- =====================================================================
SET timezone = 'Asia/Seoul';
SET max_parallel_workers_per_gather = 0;      -- 계획을 단순하게 비교
ANALYZE reservation; ANALYZE operation_log;

\echo
\echo '######## 사례 1. 장비별 예약 현황 (QRY-16)  idx_reservation_equipment_start'
\echo '---- 전 (인덱스 없음)'
BEGIN;
DROP INDEX idx_reservation_equipment_start;
EXPLAIN (ANALYZE, BUFFERS)
SELECT r.reservation_id, e.equipment_code, r.start_at, r.end_at, r.status
FROM reservation r JOIN equipment e ON e.equipment_id = r.equipment_id
WHERE e.equipment_code = 'ETCH-01'
  AND r.start_at >= '2021-03-01' AND r.start_at < '2021-04-01'
ORDER BY r.start_at LIMIT 20;
ROLLBACK;
\echo '---- 후 (인덱스 있음)'
EXPLAIN (ANALYZE, BUFFERS)
SELECT r.reservation_id, e.equipment_code, r.start_at, r.end_at, r.status
FROM reservation r JOIN equipment e ON e.equipment_id = r.equipment_id
WHERE e.equipment_code = 'ETCH-01'
  AND r.start_at >= '2021-03-01' AND r.start_at < '2021-04-01'
ORDER BY r.start_at LIMIT 20;

\echo
\echo '######## 사례 2. 사용자별 예약 내역  idx_reservation_user_start'
\echo '---- 전'
BEGIN;
DROP INDEX idx_reservation_user_start;
EXPLAIN (ANALYZE, BUFFERS)
SELECT reservation_id, equipment_id, start_at, status
FROM reservation
WHERE user_id = (SELECT user_id FROM app_user WHERE login_id = 'op_kim')
ORDER BY start_at DESC LIMIT 20;
ROLLBACK;
\echo '---- 후'
EXPLAIN (ANALYZE, BUFFERS)
SELECT reservation_id, equipment_id, start_at, status
FROM reservation
WHERE user_id = (SELECT user_id FROM app_user WHERE login_id = 'op_kim')
ORDER BY start_at DESC LIMIT 20;

\echo
\echo '######## 사례 3. 승인 대기 목록 (부분 인덱스)  idx_reservation_pending'
\echo '---- 전'
BEGIN;
DROP INDEX idx_reservation_pending;
EXPLAIN (ANALYZE, BUFFERS)
SELECT reservation_id, equipment_id, user_id, start_at
FROM reservation WHERE status = 'PENDING' ORDER BY created_at LIMIT 20;
ROLLBACK;
\echo '---- 후'
EXPLAIN (ANALYZE, BUFFERS)
SELECT reservation_id, equipment_id, user_id, start_at
FROM reservation WHERE status = 'PENDING' ORDER BY created_at LIMIT 20;

\echo
\echo '######## 사례 4. 월별·장비 종류별 통계 (QRY-28)  idx_operation_started_at'
\echo '---- 전'
BEGIN;
DROP INDEX idx_operation_started_at;
EXPLAIN (ANALYZE, BUFFERS)
SELECT to_char(date_trunc('month', o.started_at), 'YYYY-MM') AS month, t.type_name,
       count(*) AS runs, sum(o.wafer_count) AS wafers,
       round((sum(extract(epoch FROM o.ended_at - o.started_at)) / 3600)::numeric, 1) AS run_hours,
       count(*) FILTER (WHERE o.result = 'ABORTED') AS aborted
FROM operation_log o
JOIN reservation r ON r.reservation_id = o.reservation_id
JOIN equipment e ON e.equipment_id = r.equipment_id
JOIN equipment_type t ON t.type_code = e.type_code
WHERE o.started_at >= '2021-03-01' AND o.started_at < '2021-04-01' AND o.ended_at IS NOT NULL
GROUP BY 1, 2 ORDER BY 1, 2;
ROLLBACK;
\echo '---- 후'
EXPLAIN (ANALYZE, BUFFERS)
SELECT to_char(date_trunc('month', o.started_at), 'YYYY-MM') AS month, t.type_name,
       count(*) AS runs, sum(o.wafer_count) AS wafers,
       round((sum(extract(epoch FROM o.ended_at - o.started_at)) / 3600)::numeric, 1) AS run_hours,
       count(*) FILTER (WHERE o.result = 'ABORTED') AS aborted
FROM operation_log o
JOIN reservation r ON r.reservation_id = o.reservation_id
JOIN equipment e ON e.equipment_id = r.equipment_id
JOIN equipment_type t ON t.type_code = e.type_code
WHERE o.started_at >= '2021-03-01' AND o.started_at < '2021-04-01' AND o.ended_at IS NOT NULL
GROUP BY 1, 2 ORDER BY 1, 2;

\echo
\echo '######## 사례 5. 예약 시간 겹침 확인 (QRY-10)  EXCLUDE 제약의 GiST 인덱스'
\echo '---- 전 (제약·GiST 인덱스 제거)'
BEGIN;
ALTER TABLE reservation DROP CONSTRAINT ex_reservation_no_overlap;
EXPLAIN (ANALYZE, BUFFERS)
SELECT reservation_id, start_at, end_at, status FROM reservation
WHERE equipment_id = (SELECT equipment_id FROM equipment WHERE equipment_code = 'ETCH-01')
  AND status IN ('PENDING', 'APPROVED')
  AND tstzrange(start_at, end_at, '[)') && tstzrange('2021-03-10 09:00+09', '2021-03-10 12:00+09', '[)');
ROLLBACK;
\echo '---- 후'
EXPLAIN (ANALYZE, BUFFERS)
SELECT reservation_id, start_at, end_at, status FROM reservation
WHERE equipment_id = (SELECT equipment_id FROM equipment WHERE equipment_code = 'ETCH-01')
  AND status IN ('PENDING', 'APPROVED')
  AND tstzrange(start_at, end_at, '[)') && tstzrange('2021-03-10 09:00+09', '2021-03-10 12:00+09', '[)');
