-- =====================================================================
-- 응용 프로그램이 실행하는 SQL 모음 (QRY-01~46, Python 코드에는 SQL을 직접 쓰지 않는다)
-- $1, $2 … 는 psycopg에서 %s 자리표시자로 넘기는 매개변수다 (문자열 연결 금지).
-- 쓰기 작업 규칙: 트랜잭션 안에서 "장비 행을 가장 먼저 잠근다" → 같은 장비에 대한
-- 예약·승인·가동·유지보수 작업이 한 줄로 직렬화되고, 잠금 순서가 같아 교착 상태를 피한다.
-- =====================================================================

-- @QRY-01 로그인 인증
SELECT user_id, login_id, name, role
FROM app_user
WHERE login_id = $1
  AND is_active
  AND password_hash = crypt($2, password_hash);

-- @QRY-02 장비 복합 조건 검색(정렬·페이지)
SELECT e.equipment_code, t.type_name, e.name, e.location, e.status,
       (SELECT min(r.start_at)
          FROM reservation r
         WHERE r.equipment_id = e.equipment_id
           AND r.status IN ('PENDING', 'APPROVED')
           AND r.start_at > now()) AS next_reservation
FROM equipment e
JOIN equipment_type t ON t.type_code = e.type_code
WHERE ($1::text IS NULL OR e.type_code = $1)
  AND ($2::text IS NULL OR e.status = $2)
  AND ($3::text IS NULL OR e.name ILIKE '%' || $3 || '%'
                        OR e.equipment_code ILIKE '%' || $3 || '%')
ORDER BY CASE $4::text WHEN 'type'     THEN e.type_code
                       WHEN 'status'   THEN e.status
                       WHEN 'location' THEN e.location
                       ELSE e.equipment_code END,
         e.equipment_code
LIMIT $5 OFFSET ($6 - 1) * $5;

-- @QRY-03 장비 검색 건수
SELECT count(*)
FROM equipment e
WHERE ($1::text IS NULL OR e.type_code = $1)
  AND ($2::text IS NULL OR e.status = $2)
  AND ($3::text IS NULL OR e.name ILIKE '%' || $3 || '%'
                        OR e.equipment_code ILIKE '%' || $3 || '%');

-- @QRY-04 기간 내 사용 가능 장비 조회
SELECT e.equipment_code, t.type_name, e.name, e.location, e.status
FROM equipment e
JOIN equipment_type t ON t.type_code = e.type_code
WHERE e.status <> 'DOWN'
  AND ($3::text IS NULL OR e.type_code = $3)
  AND NOT EXISTS (
        SELECT 1 FROM reservation r
         WHERE r.equipment_id = e.equipment_id
           AND r.status IN ('PENDING', 'APPROVED')
           AND tstzrange(r.start_at, r.end_at, '[)') && tstzrange($1, $2, '[)'))
  AND NOT EXISTS (
        SELECT 1 FROM maintenance m
         WHERE m.equipment_id = e.equipment_id
           AND m.status IN ('SCHEDULED', 'IN_PROGRESS')
           AND tstzrange(coalesce(m.start_at, m.planned_start_at),
                         CASE WHEN m.status = 'IN_PROGRESS' AND m.planned_end_at <= now()
                              THEN 'infinity'::timestamptz ELSE m.planned_end_at END, '[)')
               && tstzrange($1, $2, '[)'))
ORDER BY e.equipment_code;

-- @QRY-05 장비 등록
INSERT INTO equipment (equipment_code, type_code, name, location, installed_at)
VALUES ($1, $2, $3, $4, $5)
RETURNING equipment_id;

-- @QRY-06 장비 행 잠금 조회(장비 코드)
SELECT equipment_id, type_code, status
FROM equipment
WHERE equipment_code = $1
FOR UPDATE;

-- @QRY-07 장비 상태 변경(조건부)
UPDATE equipment
SET status = $2, updated_at = now()
WHERE equipment_id = $1
  AND status = $3;

-- @QRY-08 장비 상태 이력 기록
INSERT INTO equipment_status_history (equipment_id, old_status, new_status, changed_by, reason)
VALUES ($1, $2, $3, $4, $5);

-- @QRY-09 예정·진행 중 유지보수와 시간 겹침 확인 (진행 중인데 예정 종료가 지났으면 완료될 때까지 차단)
SELECT m.maintenance_id, m.planned_end_at, m.status
FROM maintenance m
WHERE m.equipment_id = $1
  AND m.status IN ('SCHEDULED', 'IN_PROGRESS')
  AND tstzrange(coalesce(m.start_at, m.planned_start_at),
       CASE WHEN m.status = 'IN_PROGRESS' AND m.planned_end_at <= now()
            THEN 'infinity'::timestamptz ELSE m.planned_end_at END, '[)')
      && tstzrange($2, $3, '[)');

-- @QRY-10 예약 시간 겹침 확인
SELECT reservation_id, start_at, end_at, status
FROM reservation
WHERE equipment_id = $1
  AND status IN ('PENDING', 'APPROVED')
  AND tstzrange(start_at, end_at, '[)') && tstzrange($2, $3, '[)');

-- @QRY-11 예약 저장
INSERT INTO reservation (equipment_id, user_id, start_at, end_at, purpose)
VALUES ($1, $2, $3, $4, $5)
RETURNING reservation_id, status;

-- @QRY-12 예약 기준 장비 행 잠금
SELECT e.equipment_id, e.type_code, e.status
FROM equipment e
JOIN reservation r ON r.equipment_id = e.equipment_id
WHERE r.reservation_id = $1
FOR UPDATE OF e;

-- @QRY-13 예약 행 잠금 조회
SELECT reservation_id, equipment_id, user_id, start_at, end_at, status
FROM reservation
WHERE reservation_id = $1
FOR UPDATE;

-- @QRY-14 예약 승인(조건부)
UPDATE reservation
SET status = 'APPROVED', reviewed_by = $2, reviewed_at = now(), updated_at = now()
WHERE reservation_id = $1
  AND status = 'PENDING'
RETURNING reservation_id;

-- @QRY-15 예약 취소(조건부) — 본인 또는 관리자, 가동 기록 없을 때만
UPDATE reservation r
SET status = 'CANCELLED', cancelled_by = $2, cancel_reason = $3, updated_at = now()
WHERE r.reservation_id = $1
  AND r.status IN ('PENDING', 'APPROVED')
  AND (r.user_id = $2 OR $4::boolean)
  AND NOT EXISTS (SELECT 1 FROM operation_log o WHERE o.reservation_id = r.reservation_id)
RETURNING r.reservation_id;

-- @QRY-16 예약 현황 조회
SELECT r.reservation_id, e.equipment_code, u.login_id, u.name,
       r.start_at, r.end_at, r.status, r.purpose, a.name AS reviewer
FROM reservation r
JOIN equipment e     ON e.equipment_id = r.equipment_id
JOIN app_user  u     ON u.user_id      = r.user_id
LEFT JOIN app_user a ON a.user_id      = r.reviewed_by
WHERE ($1::text IS NULL OR e.equipment_code = $1)
  AND ($2::int  IS NULL OR r.user_id = $2)
  AND ($3::text IS NULL OR r.status = $3)
  AND r.start_at >= $4 AND r.start_at < $5
ORDER BY r.start_at
LIMIT $6 OFFSET $7;

-- @QRY-17 가동 시작 기록
INSERT INTO operation_log (reservation_id)
VALUES ($1)
RETURNING operation_id, started_at;

-- @QRY-18 가동 종료 기록(조건부)
UPDATE operation_log
SET ended_at = now(), wafer_count = $2, result = $3, note = $4
WHERE reservation_id = $1
  AND ended_at IS NULL
RETURNING operation_id, started_at, ended_at;

-- @QRY-19 예약 완료 처리
UPDATE reservation
SET status = 'COMPLETED', updated_at = now()
WHERE reservation_id = $1
  AND status = 'APPROVED';

-- @QRY-20 장비별·사용자별 사용 이력 조회
SELECT o.operation_id, e.equipment_code, u.login_id, u.name,
       o.started_at, o.ended_at,
       round((extract(epoch FROM (o.ended_at - o.started_at)) / 3600)::numeric, 2) AS hours,
       o.wafer_count, o.result
FROM operation_log o
JOIN reservation r ON r.reservation_id = o.reservation_id
JOIN equipment   e ON e.equipment_id   = r.equipment_id
JOIN app_user    u ON u.user_id        = r.user_id
WHERE ($1::text IS NULL OR e.equipment_code = $1)
  AND ($2::text IS NULL OR u.login_id = $2)
ORDER BY o.started_at DESC
LIMIT $3 OFFSET $4;

-- @QRY-21 유지보수 즉시 시작 등록(IN_PROGRESS)
INSERT INTO maintenance (equipment_id, engineer_id, maint_type, description,
                         planned_start_at, planned_end_at, start_at, status)
VALUES ($1, $2, $3, $4, now(), now() + $5 * INTERVAL '1 hour', now(), 'IN_PROGRESS')
RETURNING maintenance_id, start_at, planned_end_at;

-- @QRY-22 유지보수 시간과 겹치는 예약 자동 취소 (가동 기록이 있는 예약은 제외, $3 NULL = 끝 없음)
UPDATE reservation r
SET status = 'CANCELLED',
    cancelled_by_maintenance_id = $4::int,
    cancel_reason = '유지보수(#' || $4::text || ')로 자동 취소',
    updated_at = now()
WHERE r.equipment_id = $1
  AND r.status IN ('PENDING', 'APPROVED')
  AND tstzrange(r.start_at, r.end_at, '[)') && tstzrange($2, $3, '[)')
  AND NOT EXISTS (SELECT 1 FROM operation_log o WHERE o.reservation_id = r.reservation_id)
RETURNING r.reservation_id, r.user_id, r.start_at;

-- @QRY-23 유지보수 기준 장비 행 잠금
SELECT e.equipment_id, e.status
FROM equipment e
JOIN maintenance m ON m.equipment_id = e.equipment_id
WHERE m.maintenance_id = $1
FOR UPDATE OF e;

-- @QRY-24 유지보수 완료(조건부)
UPDATE maintenance
SET status = 'DONE', end_at = now()
WHERE maintenance_id = $1
  AND status = 'IN_PROGRESS'
RETURNING equipment_id, start_at, end_at;

-- @QRY-25 장비별 유지보수 이력 조회 (예정 포함)
SELECT m.maintenance_id, m.maint_type, m.description, u.name AS engineer,
       m.planned_start_at, m.planned_end_at, m.start_at, m.end_at, m.status
FROM maintenance m
JOIN equipment e ON e.equipment_id = m.equipment_id
JOIN app_user  u ON u.user_id      = m.engineer_id
WHERE e.equipment_code = $1
ORDER BY m.planned_start_at DESC
LIMIT $2;

-- @QRY-26 장비 상태 변경 이력 조회
SELECT h.changed_at, h.old_status, h.new_status, u.name AS changed_by, h.reason
FROM equipment_status_history h
JOIN equipment e ON e.equipment_id = h.equipment_id
JOIN app_user  u ON u.user_id      = h.changed_by
WHERE e.equipment_code = $1
  AND h.changed_at >= $2 AND h.changed_at < $3
ORDER BY h.changed_at DESC
LIMIT $4;

-- @QRY-27 기간별 장비 가동률 통계
WITH period AS (
    SELECT $1::timestamptz AS p_from, $2::timestamptz AS p_to
), ops AS (
    SELECT r.equipment_id,
           count(*)           AS runs,
           sum(o.wafer_count) AS wafers,
           sum(extract(epoch FROM least(o.ended_at, p.p_to) - greatest(o.started_at, p.p_from))) / 3600 AS run_hours
    FROM operation_log o
    JOIN reservation r ON r.reservation_id = o.reservation_id
    CROSS JOIN period p
    WHERE o.ended_at IS NOT NULL
      AND o.started_at >= p.p_from - INTERVAL '12 hours'   -- 예약 최대 길이 → started_at 인덱스 사용
      AND o.started_at <  p.p_to
      AND o.ended_at   >  p.p_from
    GROUP BY r.equipment_id
), mnt AS (
    SELECT m.equipment_id,
           sum(extract(epoch FROM least(coalesce(m.end_at, now()), p.p_to) - greatest(m.start_at, p.p_from))) / 3600 AS maint_hours
    FROM maintenance m
    CROSS JOIN period p
    WHERE m.start_at < p.p_to
      AND coalesce(m.end_at, now()) > p.p_from
    GROUP BY m.equipment_id
)
SELECT e.equipment_code, t.type_name,
       coalesce(ops.runs, 0)                               AS runs,
       coalesce(ops.wafers, 0)                             AS wafers,
       round(coalesce(ops.run_hours, 0)::numeric, 1)       AS run_hours,
       round(coalesce(mnt.maint_hours, 0)::numeric, 1)     AS maint_hours,
       round((100 * coalesce(ops.run_hours, 0)
              / (extract(epoch FROM p.p_to - p.p_from) / 3600))::numeric, 1) AS utilization_pct
FROM equipment e
JOIN equipment_type t ON t.type_code = e.type_code
CROSS JOIN period p
LEFT JOIN ops ON ops.equipment_id = e.equipment_id
LEFT JOIN mnt ON mnt.equipment_id = e.equipment_id
ORDER BY utilization_pct DESC, e.equipment_code;

-- @QRY-28 월별·장비 종류별 사용 통계
SELECT to_char(date_trunc('month', o.started_at), 'YYYY-MM') AS month,
       t.type_name,
       count(*)                                         AS runs,
       sum(o.wafer_count)                               AS wafers,
       round((sum(extract(epoch FROM o.ended_at - o.started_at)) / 3600)::numeric, 1) AS run_hours,
       count(*) FILTER (WHERE o.result = 'ABORTED')     AS aborted
FROM operation_log o
JOIN reservation    r ON r.reservation_id = o.reservation_id
JOIN equipment      e ON e.equipment_id   = r.equipment_id
JOIN equipment_type t ON t.type_code      = e.type_code
WHERE o.started_at >= $1 AND o.started_at < $2
  AND o.ended_at IS NOT NULL
GROUP BY 1, 2
ORDER BY 1, 2;

-- @QRY-29 트랜잭션 잠금 대기 시간 제한
SET LOCAL lock_timeout = '5s';

-- @QRY-30 작업자 장비 사용 자격 확인 — 이어지는 자격 기간을 합쳐 [$3, $4] 전체가 덮이는지 검사
SELECT 1 AS ok
FROM (SELECT range_agg(daterange(certified_at, expires_at, '[]')) AS covered
        FROM operator_qualification
       WHERE user_id = $1
         AND type_code = $2) q
WHERE q.covered @> daterange($3::date, $4::date, '[]');

-- @QRY-31 작업자 자격 등록·갱신(UPSERT) — 새 취득일=새 행(이력), 같은 취득일=정정, 기간 겹침은 23P01
INSERT INTO operator_qualification (user_id, type_code, certified_at, expires_at, certified_by)
VALUES ($1, $2, $3, $4, $5)
ON CONFLICT (user_id, type_code, certified_at) DO UPDATE
SET expires_at   = EXCLUDED.expires_at,
    certified_by = EXCLUDED.certified_by
RETURNING user_id, type_code, certified_at, expires_at;

-- @QRY-32 작업자 자격 현황·만료 예정 조회 (만료 예정 조회는 이미 갱신된 옛 자격 제외)
SELECT u.login_id, u.name, u.department, t.type_name,
       q.certified_at, q.expires_at,
       q.expires_at - CURRENT_DATE AS days_left,
       CASE WHEN q.expires_at < CURRENT_DATE  THEN 'EXPIRED'
            WHEN q.certified_at > CURRENT_DATE THEN 'FUTURE'
            ELSE 'VALID' END AS state
FROM operator_qualification q
JOIN app_user       u ON u.user_id   = q.user_id
JOIN equipment_type t ON t.type_code = q.type_code
WHERE ($1::text IS NULL OR u.login_id = $1)
  AND ($2::int  IS NULL
       OR (q.expires_at <= CURRENT_DATE + $2::int
           AND NOT EXISTS (SELECT 1 FROM operator_qualification n
                            WHERE n.user_id = q.user_id AND n.type_code = q.type_code
                              AND n.certified_at > q.certified_at)))
ORDER BY q.expires_at, u.login_id;

-- @QRY-33 예약 반려(조건부, 대기 상태만)
UPDATE reservation
SET status = 'REJECTED', reviewed_by = $2, reviewed_at = now(),
    cancel_reason = $3, updated_at = now()
WHERE reservation_id = $1
  AND status = 'PENDING'
RETURNING reservation_id;

-- @QRY-34 유지보수 예정 등록(SCHEDULED)
INSERT INTO maintenance (equipment_id, engineer_id, maint_type, description,
                         planned_start_at, planned_end_at, status)
VALUES ($1, $2, $3, $4, $5::timestamptz, $5::timestamptz + $6 * INTERVAL '1 hour', 'SCHEDULED')
RETURNING maintenance_id, planned_start_at, planned_end_at;

-- @QRY-35 예정 유지보수 시작(조건부, SCHEDULED → IN_PROGRESS)
UPDATE maintenance
SET status = 'IN_PROGRESS', start_at = now()
WHERE maintenance_id = $1
  AND status = 'SCHEDULED'
RETURNING equipment_id, start_at, planned_end_at;

-- @QRY-36 예정 유지보수 취소(조건부, SCHEDULED → CANCELLED)
UPDATE maintenance
SET status = 'CANCELLED'
WHERE maintenance_id = $1
  AND status = 'SCHEDULED'
RETURNING equipment_id, planned_start_at, planned_end_at;

-- @QRY-37 로그인 ID로 사용자 조회
SELECT user_id
FROM app_user
WHERE login_id = $1
  AND is_active;

-- @QRY-38 장비 정보 수정(이름·위치)
UPDATE equipment
SET name = $2, location = $3, updated_at = now()
WHERE equipment_id = $1
RETURNING equipment_code;

-- @QRY-39 사용자 비활성화(조건부, 행은 지우지 않는다)
UPDATE app_user
SET is_active = FALSE
WHERE login_id = $1
  AND is_active
RETURNING user_id;

-- @QRY-40 사용자 목록 검색(검색어·역할·페이지, total = 조건에 맞는 전체 건수)
SELECT user_id, login_id, name, role, department, is_active, created_at,
       count(*) OVER () AS total
FROM app_user
WHERE ($1::text IS NULL OR login_id ILIKE '%' || $1 || '%'
                        OR name ILIKE '%' || $1 || '%'
                        OR department ILIKE '%' || $1 || '%')
  AND ($2::text IS NULL OR role = $2)
ORDER BY login_id
LIMIT $3::bigint OFFSET ($4::bigint - 1) * $3::bigint;

-- @QRY-41 예약 목록 복합 검색(장비·사용자·상태·기간, 정렬·페이지, total = 전체 건수)
SELECT r.reservation_id, e.equipment_code, r.user_id, u.login_id, u.name,
       r.start_at, r.end_at, r.status, r.purpose, r.cancel_reason, a.name AS reviewer,
       EXISTS (SELECT 1 FROM operation_log o WHERE o.reservation_id = r.reservation_id) AS has_log,
       count(*) OVER () AS total
FROM reservation r
JOIN equipment e     ON e.equipment_id = r.equipment_id
JOIN app_user  u     ON u.user_id      = r.user_id
LEFT JOIN app_user a ON a.user_id      = r.reviewed_by
WHERE ($1::text IS NULL OR e.equipment_code = $1)
  AND ($2::int  IS NULL OR r.user_id = $2)
  AND ($3::text IS NULL OR r.status = $3)
  AND ($4::timestamptz IS NULL OR r.start_at >= $4)
  AND ($5::timestamptz IS NULL OR r.start_at <  $5)
ORDER BY CASE WHEN $6::text = 'start_asc'  THEN r.start_at END ASC,
         CASE WHEN $6::text = 'start_desc' THEN r.start_at END DESC,
         CASE $6::text WHEN 'equipment' THEN e.equipment_code
                       WHEN 'status'    THEN r.status END,
         r.reservation_id DESC
LIMIT $7::bigint OFFSET ($8::bigint - 1) * $7::bigint;

-- @QRY-42 로그인 세션의 사용자 재확인(비활성화되면 즉시 차단)
SELECT user_id, login_id, name, role
FROM app_user
WHERE user_id = $1
  AND is_active;

-- @QRY-43 장비 종류 목록
SELECT type_code, type_name
FROM equipment_type
ORDER BY type_code;

-- @QRY-44 장비 상세
SELECT e.equipment_code, e.type_code, t.type_name, e.name, e.location, e.status,
       e.installed_at, e.updated_at
FROM equipment e
JOIN equipment_type t ON t.type_code = e.type_code
WHERE e.equipment_code = $1;

-- @QRY-45 가동 대상 예약(가동 중이거나 아직 끝나지 않은 승인 예약)
SELECT r.reservation_id, e.equipment_code, e.status AS equipment_status, r.user_id, u.login_id, u.name,
       r.start_at, r.end_at, r.purpose, o.started_at,
       (o.operation_id IS NULL AND e.status = 'IDLE'
        AND now() BETWEEN r.start_at - INTERVAL '15 minutes' AND r.end_at) AS can_start
FROM reservation r
JOIN equipment e ON e.equipment_id = r.equipment_id
JOIN app_user  u ON u.user_id      = r.user_id
LEFT JOIN operation_log o ON o.reservation_id = r.reservation_id
WHERE r.status = 'APPROVED'
  AND ($1::int IS NULL OR r.user_id = $1)
  AND (o.started_at IS NOT NULL OR r.end_at >= now())
ORDER BY (o.started_at IS NULL), r.start_at
LIMIT $2;

-- @QRY-46 유지보수 목록 검색(장비·상태·페이지, total = 전체 건수)
SELECT m.maintenance_id, e.equipment_code, m.maint_type, m.description, u.name AS engineer,
       m.planned_start_at, m.planned_end_at, m.start_at, m.end_at, m.status,
       count(*) OVER () AS total
FROM maintenance m
JOIN equipment e ON e.equipment_id = m.equipment_id
JOIN app_user  u ON u.user_id      = m.engineer_id
WHERE ($1::text IS NULL OR e.equipment_code = $1)
  AND ($2::text IS NULL OR m.status = $2)
ORDER BY CASE m.status WHEN 'IN_PROGRESS' THEN 0 WHEN 'SCHEDULED' THEN 1 ELSE 2 END,
         m.planned_start_at DESC, m.maintenance_id DESC
LIMIT $3::bigint OFFSET ($4::bigint - 1) * $3::bigint;

-- @QRY-47 장비 복합 조건 검색(웹 화면용: 정렬 열 + 오름/내림, 페이지)
SELECT e.equipment_code, t.type_name, e.name, e.location, e.status,
       (SELECT min(r.start_at)
          FROM reservation r
         WHERE r.equipment_id = e.equipment_id
           AND r.status IN ('PENDING', 'APPROVED')
           AND r.start_at > now()) AS next_reservation
FROM equipment e
JOIN equipment_type t ON t.type_code = e.type_code
WHERE ($1::text IS NULL OR e.type_code = $1)
  AND ($2::text IS NULL OR e.status = $2)
  AND ($3::text IS NULL OR e.name ILIKE '%' || $3 || '%'
                        OR e.equipment_code ILIKE '%' || $3 || '%')
ORDER BY CASE WHEN $5::text = 'asc' THEN
              CASE $4::text WHEN 'type' THEN e.type_code WHEN 'name' THEN e.name
                            WHEN 'status' THEN e.status WHEN 'location' THEN e.location
                            ELSE e.equipment_code END END ASC,
         CASE WHEN $5::text = 'desc' THEN
              CASE $4::text WHEN 'type' THEN e.type_code WHEN 'name' THEN e.name
                            WHEN 'status' THEN e.status WHEN 'location' THEN e.location
                            ELSE e.equipment_code END END DESC,
         e.equipment_code
LIMIT $6::bigint OFFSET ($7::bigint - 1) * $6::bigint;

-- @QRY-48 예약 목록 복합 검색(웹 화면용: 정렬 열 + 오름/내림, 페이지, total = 전체 건수)
SELECT r.reservation_id, e.equipment_code, r.user_id, u.login_id, u.name,
       r.start_at, r.end_at, r.status, r.purpose, r.cancel_reason, a.name AS reviewer,
       EXISTS (SELECT 1 FROM operation_log o WHERE o.reservation_id = r.reservation_id) AS has_log,
       count(*) OVER () AS total
FROM reservation r
JOIN equipment e     ON e.equipment_id = r.equipment_id
JOIN app_user  u     ON u.user_id      = r.user_id
LEFT JOIN app_user a ON a.user_id      = r.reviewed_by
WHERE ($1::text IS NULL OR e.equipment_code = $1)
  AND ($2::int  IS NULL OR r.user_id = $2)
  AND ($3::text IS NULL OR r.status = $3)
  AND ($4::timestamptz IS NULL OR r.start_at >= $4)
  AND ($5::timestamptz IS NULL OR r.start_at <  $5)
ORDER BY CASE WHEN $7::text = 'asc'  AND $6::text = 'id'        THEN r.reservation_id END ASC,
         CASE WHEN $7::text = 'desc' AND $6::text = 'id'        THEN r.reservation_id END DESC,
         CASE WHEN $7::text = 'asc'  AND $6::text = 'equipment' THEN e.equipment_code END ASC,
         CASE WHEN $7::text = 'desc' AND $6::text = 'equipment' THEN e.equipment_code END DESC,
         CASE WHEN $7::text = 'asc'  AND $6::text = 'status'    THEN r.status END ASC,
         CASE WHEN $7::text = 'desc' AND $6::text = 'status'    THEN r.status END DESC,
         CASE WHEN $7::text = 'asc'  THEN r.start_at END ASC,
         CASE WHEN $7::text = 'desc' THEN r.start_at END DESC,
         r.reservation_id DESC
LIMIT $8::bigint OFFSET ($9::bigint - 1) * $8::bigint;

-- @QRY-49 사용 이력 건수(QRY-20과 같은 조건, 페이지 넘김용)
SELECT count(*)
FROM operation_log o
JOIN reservation r ON r.reservation_id = o.reservation_id
JOIN equipment   e ON e.equipment_id   = r.equipment_id
JOIN app_user    u ON u.user_id        = r.user_id
WHERE ($1::text IS NULL OR e.equipment_code = $1)
  AND ($2::text IS NULL OR u.login_id = $2);

-- @QRY-50 예약 신청 양식의 장비 목록(사용자가 오늘 유효한 자격을 가진 종류만, 상태 포함)
SELECT e.equipment_code, e.name, e.type_code, t.type_name, e.status
FROM equipment e
JOIN equipment_type t ON t.type_code = e.type_code
WHERE EXISTS (SELECT 1
                FROM operator_qualification q
               WHERE q.user_id   = $1
                 AND q.type_code = e.type_code
                 AND CURRENT_DATE BETWEEN q.certified_at AND q.expires_at)
ORDER BY e.equipment_code;

-- @QRY-51 장비의 기간 일정(신청 화면 일정 막대): 대기·승인 예약 + 예정·진행 유지보수의 차단 구간이 [$2, $3)과 겹치는 것
--         유지보수 구간은 QRY-09와 같다(진행 중인데 예정 종료가 지났으면 끝 = NULL, 완료될 때까지 차단)
SELECT s.kind, s.item_id, s.status, s.start_at, s.end_at, s.owner_id, u.name AS owner_name
FROM (SELECT 'reservation' AS kind, r.reservation_id AS item_id, r.status,
             r.start_at, r.end_at, r.user_id AS owner_id
        FROM reservation r
        JOIN equipment e ON e.equipment_id = r.equipment_id
       WHERE e.equipment_code = $1
         AND r.status IN ('PENDING', 'APPROVED')
         AND tstzrange(r.start_at, r.end_at, '[)') && tstzrange($2, $3, '[)')
      UNION ALL
      SELECT 'maintenance', m.maintenance_id, m.status,
             coalesce(m.start_at, m.planned_start_at),
             CASE WHEN m.status = 'IN_PROGRESS' AND m.planned_end_at <= now() THEN NULL
                  ELSE m.planned_end_at END,
             m.engineer_id
        FROM maintenance m
        JOIN equipment e ON e.equipment_id = m.equipment_id
       WHERE e.equipment_code = $1
         AND m.status IN ('SCHEDULED', 'IN_PROGRESS')
         AND tstzrange(coalesce(m.start_at, m.planned_start_at),
                       CASE WHEN m.status = 'IN_PROGRESS' AND m.planned_end_at <= now()
                            THEN 'infinity'::timestamptz ELSE m.planned_end_at END, '[)')
             && tstzrange($2, $3, '[)')) s
JOIN app_user u ON u.user_id = s.owner_id
ORDER BY s.start_at, s.kind, s.item_id;

-- @QRY-52 일괄 등록 미리보기: 파일의 장비 코드 중 이미 등록된 것
SELECT equipment_code
FROM equipment
WHERE equipment_code = ANY ($1::text[]);

-- @QRY-53 유지보수 등록 미리보기: 그 장비·시간과 겹치는 대기·승인 예약(QRY-22·QRY-10과 같은 조건, 읽기 전용)
--         has_log = 가동 기록 있음(자동 취소되지 않고 등록을 막는 예약)
SELECT r.reservation_id, r.status, r.start_at, r.end_at,
       EXISTS (SELECT 1 FROM operation_log o WHERE o.reservation_id = r.reservation_id) AS has_log
FROM reservation r
JOIN equipment e ON e.equipment_id = r.equipment_id
WHERE e.equipment_code = $1
  AND r.status IN ('PENDING', 'APPROVED')
  AND tstzrange(r.start_at, r.end_at, '[)') && tstzrange($2, $3, '[)')
ORDER BY r.start_at;

-- @QRY-54 장비 현황판: 장비별 상태, 지금 가동 중인 사용자, 진행 중 유지보수, 다음 예약
SELECT e.equipment_code, e.name, e.type_code, t.type_name, e.status, e.location,
       cur.user_id AS current_user_id, cur.name AS current_user_name, cur.started_at, cur.end_at AS current_end,
       mt.maintenance_id, mt.planned_end_at AS maint_end,
       nxt.reservation_id AS next_id, nxt.start_at AS next_start, nxt.status AS next_status, nxt.user_id AS next_user_id
FROM equipment e
JOIN equipment_type t ON t.type_code = e.type_code
LEFT JOIN LATERAL (SELECT r.user_id, u.name, o.started_at, r.end_at
                     FROM operation_log o
                     JOIN reservation r ON r.reservation_id = o.reservation_id
                     JOIN app_user u    ON u.user_id = r.user_id
                    WHERE r.equipment_id = e.equipment_id AND o.ended_at IS NULL
                    ORDER BY o.started_at DESC LIMIT 1) cur ON true
LEFT JOIN LATERAL (SELECT m.maintenance_id, m.planned_end_at
                     FROM maintenance m
                    WHERE m.equipment_id = e.equipment_id AND m.status = 'IN_PROGRESS'
                    LIMIT 1) mt ON true
LEFT JOIN LATERAL (SELECT r.reservation_id, r.start_at, r.status, r.user_id
                     FROM reservation r
                    WHERE r.equipment_id = e.equipment_id
                      AND r.status IN ('PENDING', 'APPROVED') AND r.start_at > now()
                    ORDER BY r.start_at LIMIT 1) nxt ON true
WHERE ($1::text IS NULL OR e.type_code = $1)
ORDER BY e.equipment_code;

-- @QRY-55 예약 시간표: 모든 장비(종류 필터)의 기간 일정 — QRY-51과 같은 구간 정의, 장비 코드 포함
SELECT s.equipment_code, s.kind, s.item_id, s.status, s.start_at, s.end_at, s.owner_id, u.name AS owner_name
FROM (SELECT e.equipment_code, 'reservation' AS kind, r.reservation_id AS item_id, r.status,
             r.start_at, r.end_at, r.user_id AS owner_id
        FROM reservation r
        JOIN equipment e ON e.equipment_id = r.equipment_id
       WHERE ($1::text IS NULL OR e.type_code = $1)
         AND r.status IN ('PENDING', 'APPROVED')
         AND tstzrange(r.start_at, r.end_at, '[)') && tstzrange($2, $3, '[)')
      UNION ALL
      SELECT e.equipment_code, 'maintenance', m.maintenance_id, m.status,
             coalesce(m.start_at, m.planned_start_at),
             CASE WHEN m.status = 'IN_PROGRESS' AND m.planned_end_at <= now() THEN NULL
                  ELSE m.planned_end_at END,
             m.engineer_id
        FROM maintenance m
        JOIN equipment e ON e.equipment_id = m.equipment_id
       WHERE ($1::text IS NULL OR e.type_code = $1)
         AND m.status IN ('SCHEDULED', 'IN_PROGRESS')
         AND tstzrange(coalesce(m.start_at, m.planned_start_at),
                       CASE WHEN m.status = 'IN_PROGRESS' AND m.planned_end_at <= now()
                            THEN 'infinity'::timestamptz ELSE m.planned_end_at END, '[)')
             && tstzrange($2, $3, '[)')) s
JOIN app_user u ON u.user_id = s.owner_id
ORDER BY s.equipment_code, s.start_at, s.kind, s.item_id;
