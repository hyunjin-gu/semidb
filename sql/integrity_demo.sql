\set VERBOSITY verbose
-- ① 중복 키 → 23505 (equipment_code UNIQUE)
INSERT INTO equipment(equipment_code, type_code, name, location, installed_at)
VALUES ('ETCH-01', 'ETCH', 'dup', 'FAB1', '2024-01-01');
-- ② 없는 FK → 23503 (존재하지 않는 장비 종류)
INSERT INTO equipment(equipment_code, type_code, name, location, installed_at)
VALUES ('NEW-99', 'NOPE', 'x', 'FAB1', '2024-01-01');
-- ③ 없는 FK → 23503 (존재하지 않는 사용자)
INSERT INTO reservation(equipment_id, user_id, start_at, end_at, purpose)
VALUES (1, 9999, '2030-01-01 09:00+09', '2030-01-01 10:00+09', 'fk test');
-- ④ 허용되지 않는 값 → 23514
UPDATE equipment SET status = 'BROKEN' WHERE equipment_code = 'ETCH-01';
-- 변화 없음 확인
SELECT count(*) FROM equipment;
SELECT count(*) FROM reservation WHERE purpose = 'fk test';