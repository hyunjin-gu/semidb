-- =====================================================================
-- check.sql — 데이터 정합성 점검 (읽기 전용, 데이터를 바꾸지 않는다)
-- 실행: psql -v ON_ERROR_STOP=1 -f sql/check.sql
--
-- CHECK·EXCLUDE·FK가 막지 못하는 "테이블 사이의 일관성"만 점검한다.
-- 각 행 = 점검 1건. violations = 위반 건수(0이어야 정상), sample = 위반 ID 최대 10개.
-- result 열이 모두 OK이면 통과. (C14·C16 번호는 결번)
-- =====================================================================
SET timezone = 'Asia/Seoul';
SET default_transaction_read_only = on;

WITH
-- 유지보수가 예약을 막는 구간 (BR-3): SCHEDULED=[planned_start,planned_end),
-- IN_PROGRESS=[start_at, planned_end) — 예정 종료가 지났으면 완료될 때까지 무한대
maint_block AS (
    SELECT maintenance_id, equipment_id,
           CASE status
               WHEN 'SCHEDULED' THEN tstzrange(planned_start_at, planned_end_at, '[)')
               ELSE tstzrange(start_at,
                              CASE WHEN planned_end_at > now() THEN planned_end_at END, '[)')
           END AS blk
    FROM maintenance
    WHERE status IN ('SCHEDULED', 'IN_PROGRESS')
),
open_op AS (            -- 가동 중(종료 전)인 가동 기록과 장비
    SELECT o.operation_id, o.reservation_id, r.equipment_id
    FROM operation_log o JOIN reservation r USING (reservation_id)
    WHERE o.ended_at IS NULL
),
last_hist AS (          -- 장비별 마지막 상태 이력
    SELECT DISTINCT ON (equipment_id) equipment_id, new_status
    FROM equipment_status_history
    ORDER BY equipment_id, changed_at DESC, history_id DESC
),
chain AS (              -- 이력의 앞뒤 연결: old_status = 직전 new_status
    SELECT history_id, equipment_id, old_status,
           lag(new_status) OVER (PARTITION BY equipment_id
                                 ORDER BY changed_at, history_id) AS prev_new
    FROM equipment_status_history
),
checks(check_id, description, bad_ids) AS (
    -- ---- 장비 상태 ↔ 가동·유지보수 ----
    SELECT 'C01', 'RUNNING 장비 ⇔ 가동 중 기록 정확히 1건 (BR-6, 장비 ID)',
           (SELECT array_agg(e.equipment_id ORDER BY e.equipment_id)
            FROM equipment e
            WHERE (e.status = 'RUNNING') <>
                  ((SELECT count(*) FROM open_op x WHERE x.equipment_id = e.equipment_id) = 1)
               OR (SELECT count(*) FROM open_op x WHERE x.equipment_id = e.equipment_id) > 1)
    UNION ALL
    SELECT 'C02', 'MAINTENANCE 장비 ⇔ 진행 중 유지보수 1건 (BR-4, 장비 ID)',
           (SELECT array_agg(e.equipment_id ORDER BY e.equipment_id)
            FROM equipment e
            WHERE (e.status = 'MAINTENANCE') <>
                  EXISTS (SELECT 1 FROM maintenance m
                          WHERE m.equipment_id = e.equipment_id AND m.status = 'IN_PROGRESS'))
    UNION ALL
    SELECT 'C03', '장비 현재 상태 = 마지막 상태 이력의 new_status (BR-8, 이력 있는 장비만)',
           (SELECT array_agg(e.equipment_id ORDER BY e.equipment_id)
            FROM equipment e JOIN last_hist h USING (equipment_id)
            WHERE e.status <> h.new_status)
    UNION ALL
    SELECT 'C04', '상태 이력 연결: old_status = 직전 new_status (history_id)',
           (SELECT array_agg(history_id ORDER BY history_id)
            FROM chain WHERE prev_new IS NOT NULL AND old_status <> prev_new)
    UNION ALL
    SELECT 'C05', '수동 변경 외 허용되지 않는 이력 없음: DOWN↔RUNNING·DOWN↔MAINTENANCE 직행 (history_id)',
           (SELECT array_agg(history_id ORDER BY history_id)
            FROM equipment_status_history
            WHERE (old_status = 'DOWN' AND new_status IN ('RUNNING', 'MAINTENANCE'))
               OR (new_status = 'DOWN' AND old_status IN ('RUNNING', 'MAINTENANCE')))
    -- ---- 예약 ↔ 가동 기록 ----
    UNION ALL
    SELECT 'C06', '가동 기록은 APPROVED·COMPLETED 예약에만 존재 (reservation_id)',
           (SELECT array_agg(r.reservation_id ORDER BY r.reservation_id)
            FROM operation_log o JOIN reservation r USING (reservation_id)
            WHERE r.status NOT IN ('APPROVED', 'COMPLETED'))
    UNION ALL
    SELECT 'C07', 'COMPLETED 예약 ⇔ 종료된 가동 기록 (reservation_id)',
           (SELECT array_agg(r.reservation_id ORDER BY r.reservation_id)
            FROM reservation r LEFT JOIN operation_log o USING (reservation_id)
            WHERE (r.status = 'COMPLETED') <> (o.ended_at IS NOT NULL))
    UNION ALL
    SELECT 'C08', '가동 중(종료 전) 기록의 예약은 APPROVED (reservation_id)',
           (SELECT array_agg(o.reservation_id ORDER BY o.reservation_id)
            FROM open_op o JOIN reservation r USING (reservation_id)
            WHERE r.status <> 'APPROVED')
    UNION ALL
    SELECT 'C09', '가동 시작 시각이 예약 시작 15분 전 ~ 예약 종료 사이 (BR-6, reservation_id)',
           (SELECT array_agg(r.reservation_id ORDER BY r.reservation_id)
            FROM operation_log o JOIN reservation r USING (reservation_id)
            WHERE o.started_at < r.start_at - INTERVAL '15 minutes' OR o.started_at > r.end_at)
    -- ---- 처리자·취소 원인의 역할/관계 ----
    UNION ALL
    SELECT 'C10', '승인·반려 처리자(reviewed_by)는 ADMIN (BR-10, reservation_id)',
           (SELECT array_agg(r.reservation_id ORDER BY r.reservation_id)
            FROM reservation r JOIN app_user u ON u.user_id = r.reviewed_by
            WHERE u.role <> 'ADMIN')
    UNION ALL
    SELECT 'C11', '처리 시각이 신청 시각보다 이르지 않음: reviewed_at ≥ created_at (reservation_id)',
           (SELECT array_agg(reservation_id ORDER BY reservation_id)
            FROM reservation WHERE reviewed_at < created_at)
    UNION ALL
    SELECT 'C12', '직접 취소자(cancelled_by)는 예약 본인 또는 ADMIN (BR-7, reservation_id)',
           (SELECT array_agg(r.reservation_id ORDER BY r.reservation_id)
            FROM reservation r JOIN app_user u ON u.user_id = r.cancelled_by
            WHERE r.cancelled_by <> r.user_id AND u.role <> 'ADMIN')
    UNION ALL
    SELECT 'C13', '취소된 예약에는 가동 기록 없음 (BR-7, reservation_id)',
           (SELECT array_agg(r.reservation_id ORDER BY r.reservation_id)
            FROM reservation r JOIN operation_log o USING (reservation_id)
            WHERE r.status = 'CANCELLED')
    UNION ALL
    SELECT 'C15', '유지보수 담당자(engineer_id)는 ENGINEER (maintenance_id)',
           (SELECT array_agg(m.maintenance_id ORDER BY m.maintenance_id)
            FROM maintenance m JOIN app_user u ON u.user_id = m.engineer_id
            WHERE u.role <> 'ENGINEER')
    UNION ALL
    SELECT 'C17', '같은 장비의 DONE·IN_PROGRESS 유지보수 실제 구간이 서로 겹치지 않음 (maintenance_id)',
           (SELECT array_agg(DISTINCT a.maintenance_id ORDER BY a.maintenance_id)
            FROM maintenance a JOIN maintenance b
              ON a.equipment_id = b.equipment_id AND a.maintenance_id < b.maintenance_id
            WHERE a.status IN ('IN_PROGRESS', 'DONE') AND b.status IN ('IN_PROGRESS', 'DONE')
              AND tstzrange(a.start_at, coalesce(a.end_at, 'infinity'), '[)') &&
                  tstzrange(b.start_at, coalesce(b.end_at, 'infinity'), '[)'))
    -- ---- BR-3/5: 차단 구간과 겹치는 살아 있는 예약 ----
    UNION ALL
    SELECT 'C18', '대기·승인 예약(가동 기록 없음)이 예정·진행 유지보수 차단 구간과 겹치지 않음 (BR-3·5, reservation_id)',
           (SELECT array_agg(DISTINCT r.reservation_id ORDER BY r.reservation_id)
            FROM reservation r JOIN maint_block b USING (equipment_id)
            WHERE r.status IN ('PENDING', 'APPROVED')
              AND NOT EXISTS (SELECT 1 FROM operation_log o WHERE o.reservation_id = r.reservation_id)
              AND tstzrange(r.start_at, r.end_at, '[)') && b.blk)
    -- ---- BR-9: 자격 ----
    UNION ALL
    SELECT 'C19', '가동 시작일에 해당 장비 종류 자격이 유효 (BR-9, reservation_id)',
           (SELECT array_agg(r.reservation_id ORDER BY r.reservation_id)
            FROM operation_log o
            JOIN reservation r USING (reservation_id)
            JOIN equipment e ON e.equipment_id = r.equipment_id
            WHERE NOT EXISTS (
                SELECT 1 FROM operator_qualification q
                WHERE q.user_id = r.user_id AND q.type_code = e.type_code
                  AND (o.started_at AT TIME ZONE 'Asia/Seoul')::date BETWEEN q.certified_at AND q.expires_at))
    UNION ALL
    SELECT 'C20', '자격 등록자(certified_by)는 ADMIN (user_id)',
           (SELECT array_agg(DISTINCT q.user_id ORDER BY q.user_id)
            FROM operator_qualification q JOIN app_user u ON u.user_id = q.certified_by
            WHERE u.role <> 'ADMIN')
    -- ---- 기타 ----
    UNION ALL
    SELECT 'C21', '비활성 계정에 진행 중인 대기·승인 예약 없음 (reservation_id)',
           (SELECT array_agg(r.reservation_id ORDER BY r.reservation_id)
            FROM reservation r JOIN app_user u USING (user_id)
            WHERE NOT u.is_active AND r.status IN ('PENDING', 'APPROVED') AND r.end_at > now())
    UNION ALL
    SELECT 'C22', '비밀번호가 평문이 아닌 해시로 저장됨 (user_id)',
           (SELECT array_agg(user_id ORDER BY user_id)
            FROM app_user WHERE password_hash !~ '^\$2[aby]\$\d\d\$')
)
SELECT check_id,
       description,
       coalesce(cardinality(bad_ids), 0)                         AS violations,
       CASE WHEN coalesce(cardinality(bad_ids), 0) = 0 THEN 'OK' ELSE 'FAIL' END AS result,
       (SELECT string_agg(x::text, ',') FROM unnest(bad_ids[1:10]) x) AS sample
FROM checks
ORDER BY check_id;

-- 요약
WITH t AS (SELECT count(*) AS n_reservation FROM reservation)
SELECT (SELECT count(*) FROM equipment)              AS equipment,
       (SELECT count(*) FROM app_user)               AS users,
       t.n_reservation                               AS reservations,
       (SELECT count(*) FROM operation_log)          AS operations,
       (SELECT count(*) FROM maintenance)            AS maintenances
FROM t;
