-- =====================================================================
-- 초기 데이터 (schema.sql 실행 후)
-- 실행: psql -v ON_ERROR_STOP=1 -f sql/seed.sql
-- 이력 데이터는 setseed로 고정해 몇 번을 실행해도 같은 데이터가 만들어진다.
-- 모든 계정의 시연용 비밀번호: pass1234 (실제 운영에서는 사용 금지)
-- =====================================================================
BEGIN;

SELECT setseed(0.42);

-- ---------------------------------------------------------------------
-- 사용자 12명 (관리자 1, 엔지니어 3, 작업자 8)
-- ---------------------------------------------------------------------
INSERT INTO app_user (login_id, password_hash, name, role, department) VALUES
 ('admin',    crypt('pass1234', gen_salt('bf', 8)), '관리자',  'ADMIN',    '생산관리팀'),
 ('eng_park', crypt('pass1234', gen_salt('bf', 8)), '박정비',  'ENGINEER', '설비기술팀'),
 ('eng_lee',  crypt('pass1234', gen_salt('bf', 8)), '이설비',  'ENGINEER', '설비기술팀'),
 ('eng_choi', crypt('pass1234', gen_salt('bf', 8)), '최보전',  'ENGINEER', '설비기술팀'),
 ('op_kim',   crypt('pass1234', gen_salt('bf', 8)), '김작업',  'OPERATOR', '식각공정팀'),
 ('op_lee',   crypt('pass1234', gen_salt('bf', 8)), '이공정',  'OPERATOR', '증착공정팀'),
 ('op_jung',  crypt('pass1234', gen_salt('bf', 8)), '정웨이퍼','OPERATOR', '증착공정팀'),
 ('op_han',   crypt('pass1234', gen_salt('bf', 8)), '한라인',  'OPERATOR', '식각공정팀'),
 ('op_yoon',  crypt('pass1234', gen_salt('bf', 8)), '윤클린',  'OPERATOR', 'CMP공정팀'),
 ('op_song',  crypt('pass1234', gen_salt('bf', 8)), '송노광',  'OPERATOR', '포토공정팀'),
 ('op_kang',  crypt('pass1234', gen_salt('bf', 8)), '강박막',  'OPERATOR', '증착공정팀'),
 ('op_cho',   crypt('pass1234', gen_salt('bf', 8)), '조수율',  'OPERATOR', '포토공정팀');

-- ---------------------------------------------------------------------
-- 장비 종류 5개, 장비 12대
-- ---------------------------------------------------------------------
INSERT INTO equipment_type (type_code, type_name, description) VALUES
 ('ETCH',  'Etcher',               '플라즈마 건식 식각 장비'),
 ('CVD',   'CVD',                  '화학기상증착 장비'),
 ('PVD',   'PVD (Sputter)',        '물리기상증착(스퍼터링) 장비'),
 ('CMP',   'CMP',                  '화학적 기계적 연마 장비'),
 ('LITHO', 'Lithography Scanner',  '노광 장비');

INSERT INTO equipment (equipment_code, type_code, name, location, installed_at) VALUES
 ('ETCH-01',  'ETCH',  'Dry Etcher #1',      'FAB1-BAY1', '2022-03-02'),
 ('ETCH-02',  'ETCH',  'Dry Etcher #2',      'FAB1-BAY1', '2022-03-02'),
 ('ETCH-03',  'ETCH',  'Dry Etcher #3',      'FAB1-BAY2', '2023-07-15'),
 ('CVD-01',   'CVD',   'PECVD Chamber #1',   'FAB1-BAY3', '2021-11-20'),
 ('CVD-02',   'CVD',   'PECVD Chamber #2',   'FAB1-BAY3', '2021-11-20'),
 ('CVD-03',   'CVD',   'LPCVD Furnace #1',   'FAB1-BAY4', '2024-01-10'),
 ('PVD-01',   'PVD',   'Sputter #1',         'FAB1-BAY5', '2022-08-08'),
 ('PVD-02',   'PVD',   'Sputter #2',         'FAB1-BAY5', '2022-08-08'),
 ('CMP-01',   'CMP',   'CMP Polisher #1',    'FAB1-BAY6', '2023-02-01'),
 ('CMP-02',   'CMP',   'CMP Polisher #2',    'FAB1-BAY6', '2023-02-01'),
 ('LITHO-01', 'LITHO', 'ArF Scanner #1',     'FAB1-BAY7', '2021-05-17'),
 ('LITHO-02', 'LITHO', 'KrF Scanner #1',     'FAB1-BAY7', '2020-09-30');

-- ---------------------------------------------------------------------
-- 작업자 장비 사용 자격 (부서 주력 장비 + 일부 교차 자격)
--  * op_cho 의 LITHO 자격은 2026-11-30 만료 → 시연 시점에는 만료 상태
--  * op_jung 은 PVD 자격 없음 → 자격 없는 예약 거부 시연용
-- ---------------------------------------------------------------------
INSERT INTO operator_qualification (user_id, type_code, certified_at, expires_at, certified_by)
SELECT u.user_id, v.type_code, v.c::date, v.x::date, 1
FROM (VALUES
  ('op_kim',  'ETCH',  '2025-03-02', '2027-03-01'),
  ('op_kim',  'CMP',   '2025-09-15', '2027-09-14'),
  ('op_han',  'ETCH',  '2025-06-10', '2027-06-09'),
  ('op_yoon', 'ETCH',  '2025-11-03', '2027-11-02'),
  ('op_yoon', 'CMP',   '2025-02-17', '2027-02-16'),
  ('op_lee',  'CVD',   '2025-04-01', '2027-03-31'),
  ('op_lee',  'PVD',   '2025-04-01', '2027-03-31'),
  ('op_jung', 'CVD',   '2025-08-20', '2027-08-19'),
  ('op_kang', 'CVD',   '2025-05-12', '2027-05-11'),
  ('op_kang', 'PVD',   '2025-05-12', '2027-05-11'),
  ('op_song', 'LITHO', '2025-07-07', '2027-07-06'),
  ('op_cho',  'LITHO', '2024-12-01', '2026-11-30')
) AS v(login, type_code, c, x)
JOIN app_user u ON u.login_id = v.login;

-- ---------------------------------------------------------------------
-- 과거 유지보수 이력: 장비마다 30일 간격 정기점검(PM) 3회 (2026-08-28 ~)
-- ---------------------------------------------------------------------
INSERT INTO maintenance (equipment_id, engineer_id, maint_type, description,
                         planned_start_at, planned_end_at, start_at, end_at, status)
SELECT e.equipment_id,
       (SELECT user_id FROM app_user WHERE login_id =
            (ARRAY['eng_park','eng_lee','eng_choi'])[1 + (e.equipment_id + k) % 3]),
       'PM',
       '정기 예방점검 (' || k || '차)',
       t.s, t.s + INTERVAL '6 hours', t.s, t.s + INTERVAL '5 hours', 'DONE'
FROM equipment e
CROSS JOIN generate_series(0, 2) AS k
CROSS JOIN LATERAL (
    SELECT TIMESTAMPTZ '2026-08-28 08:00+09'
           + (k * 30 + e.equipment_id % 5) * INTERVAL '1 day' AS s
) t;

-- ---------------------------------------------------------------------
-- 과거 예약 이력 (2026-08-24 ~ 2026-11-22, 4시간 슬롯 중 약 25%)
-- 유지보수 시간과 겹치는 슬롯은 제외
-- ---------------------------------------------------------------------
INSERT INTO reservation (equipment_id, user_id, start_at, end_at, purpose,
                         status, reviewed_by, reviewed_at, cancelled_by, cancel_reason,
                         created_at, updated_at)
SELECT s.equipment_id,
       -- 그 장비 종류 자격을 가진 작업자 중 한 명 (난수 draw로 순번 선택)
       (SELECT q.user_id FROM operator_qualification q
         WHERE q.type_code = s.type_code
         ORDER BY q.user_id
         OFFSET s.draw % (SELECT count(*) FROM operator_qualification q2 WHERE q2.type_code = s.type_code)
         LIMIT 1),
       s.slot_start,
       s.slot_start + s.dur,
       (ARRAY['양산 Lot 진행','공정 조건 평가','신규 레시피 테스트','모니터 웨이퍼 측정','고객 샘플 진행'])
           [1 + floor(random() * 5)::int],
       CASE WHEN s.r < 0.9 THEN 'COMPLETED' ELSE 'CANCELLED' END,
       CASE WHEN s.r < 0.9 THEN 1 ELSE NULL END,                          -- reviewed_by
       CASE WHEN s.r < 0.9 THEN s.slot_start - INTERVAL '2 days' + INTERVAL '1 hour' END,  -- reviewed_at
       -- cancelled_by: 승인 전에 신청자 본인이 취소 (신청자 선택 식은 위 user_id 와 같다)
       CASE WHEN s.r < 0.9 THEN NULL ELSE
            (SELECT q.user_id FROM operator_qualification q
              WHERE q.type_code = s.type_code
              ORDER BY q.user_id
              OFFSET s.draw % (SELECT count(*) FROM operator_qualification q2 WHERE q2.type_code = s.type_code)
              LIMIT 1) END,
       CASE WHEN s.r < 0.9 THEN NULL ELSE '작업 일정 변경' END,
       s.slot_start - INTERVAL '2 days',
       s.slot_start + s.dur
FROM (
    SELECT e.equipment_id, e.type_code,
           TIMESTAMPTZ '2026-08-24 00:00+09' + g * INTERVAL '4 hours'      AS slot_start,
           (2 + floor(random() * 3)::int) * INTERVAL '1 hour'              AS dur,
           floor(random() * 8)::int                                        AS draw,
           random() AS pick,
           random() AS r
    FROM equipment e
    CROSS JOIN generate_series(0, 6 * 91 - 1) AS g
) s
WHERE s.pick < 0.25
  AND NOT EXISTS (
      SELECT 1 FROM maintenance m
      WHERE m.equipment_id = s.equipment_id
        AND tstzrange(m.start_at, m.end_at) && tstzrange(s.slot_start, s.slot_start + s.dur));

-- 완료된 예약의 가동 기록
INSERT INTO operation_log (reservation_id, started_at, ended_at, wafer_count, result, note)
SELECT r.reservation_id,
       r.start_at + (floor(random() * 10)::int) * INTERVAL '1 minute',
       r.end_at   - (5 + floor(random() * 20)::int) * INTERVAL '1 minute',
       CASE WHEN x.a < 0.03 THEN floor(random() * 10)::int ELSE 13 + floor(random() * 13)::int END,
       CASE WHEN x.a < 0.03 THEN 'ABORTED' ELSE 'NORMAL' END,
       CASE WHEN x.a < 0.03 THEN '챔버 압력 알람으로 중단' END
FROM reservation r
CROSS JOIN LATERAL (SELECT random() AS a, r.reservation_id AS keep) x
WHERE r.status = 'COMPLETED';

-- 과거 상태 변경 이력: 가동(IDLE→RUNNING→IDLE), 유지보수(IDLE→MAINTENANCE→IDLE)
INSERT INTO equipment_status_history (equipment_id, old_status, new_status, changed_by, changed_at, reason)
SELECT r.equipment_id, 'IDLE', 'RUNNING', r.user_id, o.started_at, '가동 시작 (예약 ' || r.reservation_id || ')'
FROM operation_log o JOIN reservation r ON r.reservation_id = o.reservation_id
UNION ALL
SELECT r.equipment_id, 'RUNNING', 'IDLE', r.user_id, o.ended_at, '가동 종료 (예약 ' || r.reservation_id || ')'
FROM operation_log o JOIN reservation r ON r.reservation_id = o.reservation_id
UNION ALL
SELECT m.equipment_id, 'IDLE', 'MAINTENANCE', m.engineer_id, m.start_at, '유지보수 시작 (' || m.maint_type || ')'
FROM maintenance m
UNION ALL
SELECT m.equipment_id, 'MAINTENANCE', 'IDLE', m.engineer_id, m.end_at, '유지보수 완료'
FROM maintenance m
ORDER BY 5;

-- ---------------------------------------------------------------------
-- 현재 상태 (시연용)
--  * CVD-02 : 유지보수 진행 중 (2026-11-23 ~ 2026-12-24 예정)
--  * PVD-02 : 고장(DOWN)
--  * 2026-12-21 ~ 22 에 승인/대기 예약 몇 건
-- ---------------------------------------------------------------------
INSERT INTO maintenance (equipment_id, engineer_id, maint_type, description,
                         planned_start_at, planned_end_at, start_at, status)
SELECT equipment_id, 2, 'REPAIR', 'RF 제너레이터 교체 및 챔버 세정',
       '2026-11-23 09:00+09', '2026-12-24 18:00+09', '2026-11-23 09:00+09', 'IN_PROGRESS'
FROM equipment WHERE equipment_code = 'CVD-02';

UPDATE equipment SET status = 'MAINTENANCE', updated_at = '2026-11-23 09:00+09'
WHERE equipment_code = 'CVD-02';
INSERT INTO equipment_status_history (equipment_id, old_status, new_status, changed_by, changed_at, reason)
SELECT equipment_id, 'IDLE', 'MAINTENANCE', 2, '2026-11-23 09:00+09', '유지보수 시작 (REPAIR)'
FROM equipment WHERE equipment_code = 'CVD-02';

UPDATE equipment SET status = 'DOWN', updated_at = '2026-11-22 14:30+09'
WHERE equipment_code = 'PVD-02';
INSERT INTO equipment_status_history (equipment_id, old_status, new_status, changed_by, changed_at, reason)
SELECT equipment_id, 'IDLE', 'DOWN', 3, '2026-11-22 14:30+09', '타깃 냉각수 누수 — 부품 입고 대기'
FROM equipment WHERE equipment_code = 'PVD-02';

INSERT INTO reservation (equipment_id, user_id, start_at, end_at, purpose, status, reviewed_by, reviewed_at, created_at)
SELECT e.equipment_id, u.user_id, v.s::timestamptz, v.e::timestamptz, v.p, v.st,
       CASE WHEN v.st = 'APPROVED' THEN 1 END,
       CASE WHEN v.st = 'APPROVED' THEN TIMESTAMPTZ '2026-12-15 10:00+09' END,
       TIMESTAMPTZ '2026-12-14 09:00+09'   -- 신청 시각: 승인(reviewed_at)보다 이른 고정 시각
FROM (VALUES
  ('ETCH-01', 'op_kim',  '2026-12-21 09:00+09', '2026-12-21 13:00+09', '양산 Lot A2611 식각', 'APPROVED'),
  ('ETCH-01', 'op_han',  '2026-12-21 14:00+09', '2026-12-21 17:00+09', '신규 레시피 테스트',  'PENDING'),
  ('CVD-01',  'op_lee',  '2026-12-21 10:00+09', '2026-12-21 16:00+09', 'SiN 증착 평가',       'APPROVED'),
  ('PVD-01',  'op_kang', '2026-12-22 09:00+09', '2026-12-22 12:00+09', 'Ti/TiN 배리어 증착',  'PENDING'),
  ('LITHO-01','op_song', '2026-12-22 13:00+09', '2026-12-22 18:00+09', 'Via 레이어 노광',     'APPROVED')
) AS v(code, login, s, e, p, st)
JOIN equipment e ON e.equipment_code = v.code
JOIN app_user  u ON u.login_id = v.login;

COMMIT;

ANALYZE app_user, equipment_type, equipment, operator_qualification, reservation,
        operation_log, maintenance, equipment_status_history;
