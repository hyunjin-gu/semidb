-- =====================================================================
-- 성능 시험용 대량 데이터: 예약 100,000행 + 가동 이력 100,000행 (purpose = 'PERF')
--   실행:  psql -v ON_ERROR_STOP=1 -f tests/seed_perf.sql
--   제거:  ... -v cleanup=1 -f tests/seed_perf.sql      (PERF 행만 삭제, 시드 데이터는 그대로)
-- 장비마다 3시간 간격의 2시간 슬롯을 2020-01-01부터 이어 붙이므로 EXCLUDE(겹침 금지)를 지키며,
-- 기존 시드(2026년)와도 겹치지 않는다. 난수는 setseed로 고정(같은 DB면 항상 같은 결과).
-- =====================================================================
BEGIN;
SET LOCAL timezone = 'Asia/Seoul';

-- 다시 실행해도 되도록 이전 PERF 행을 먼저 지운다
DELETE FROM operation_log
 WHERE reservation_id IN (SELECT reservation_id FROM reservation WHERE purpose = 'PERF');
DELETE FROM reservation WHERE purpose = 'PERF';

\if :{?cleanup}
COMMIT;
\echo 'PERF 행 삭제 완료'
SELECT (SELECT count(*) FROM reservation) AS reservations,
       (SELECT count(*) FROM operation_log) AS operation_logs;
\quit
\endif

SELECT setseed(0.42);

WITH eq AS (
    SELECT equipment_id, row_number() OVER (ORDER BY equipment_id) - 1 AS k FROM equipment
), ne AS (SELECT count(*)::int AS n FROM eq),
op AS (
    SELECT user_id, row_number() OVER (ORDER BY user_id) - 1 AS k
    FROM app_user WHERE role = 'OPERATOR' AND is_active
), no AS (SELECT count(*)::int AS n FROM op),
adm AS (SELECT min(user_id) AS user_id FROM app_user WHERE role = 'ADMIN'),
slots AS (
    SELECT g,
           g % ne.n                                              AS eq_k,
           (g * 7919) % no.n                                     AS op_k,
           timestamptz '2020-01-01 00:00+09' + (g / ne.n) * INTERVAL '3 hours' AS start_at
    FROM generate_series(0, 99999) g, ne, no
)
INSERT INTO reservation (equipment_id, user_id, start_at, end_at, purpose, status,
                         reviewed_by, reviewed_at, created_at, updated_at)
SELECT eq.equipment_id, op.user_id, s.start_at, s.start_at + INTERVAL '2 hours',
       'PERF', 'COMPLETED', adm.user_id, s.start_at - INTERVAL '2 days' + INTERVAL '1 hour',
       s.start_at - INTERVAL '2 days', s.start_at + INTERVAL '2 hours'
FROM slots s
JOIN eq ON eq.k = s.eq_k
JOIN op ON op.k = s.op_k
CROSS JOIN adm;

INSERT INTO operation_log (reservation_id, started_at, ended_at, wafer_count, result)
SELECT r.reservation_id, r.start_at,
       r.start_at + (60 + r.reservation_id % 50) * INTERVAL '1 minute',
       5 + (r.reservation_id * 13) % 20,
       CASE WHEN r.reservation_id % 20 = 0 THEN 'ABORTED' ELSE 'NORMAL' END
FROM reservation r
WHERE r.purpose = 'PERF';

COMMIT;
ANALYZE reservation;
ANALYZE operation_log;

SELECT (SELECT count(*) FROM reservation WHERE purpose = 'PERF')  AS perf_reservations,
       (SELECT count(*) FROM operation_log o JOIN reservation r USING (reservation_id)
         WHERE r.purpose = 'PERF')                                  AS perf_operations,
       (SELECT count(*) FROM reservation)                           AS reservations_total;
