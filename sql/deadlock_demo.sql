-- =====================================================================
-- TEST-15 교착 상태 실험 (DBeaver SQL 편집기 2개, 두 창 모두 Manual Commit 모드)
-- 각 줄을 표시된 순서대로 한 줄씩 Ctrl+Enter로 실행한다.
-- =====================================================================

-- ---------------------------------------------------------------------
-- 실험 ① 반대 순서로 잠금 → 교착 상태 발생
-- ---------------------------------------------------------------------
-- [1] 편집기 A
BEGIN;
SELECT equipment_code FROM equipment WHERE equipment_code = 'ETCH-01' FOR UPDATE;

-- [2] 편집기 B
BEGIN;
SELECT equipment_code FROM equipment WHERE equipment_code = 'ETCH-02' FOR UPDATE;

-- [3] 편집기 A  → B가 ETCH-02를 잡고 있어서 대기 상태가 된다
SELECT equipment_code FROM equipment WHERE equipment_code = 'ETCH-02' FOR UPDATE;

-- [4] 편집기 B  → 서로 상대를 기다리는 교착 상태.
--     약 1초(deadlock_timeout) 뒤 둘 중 한쪽이
--     "ERROR: deadlock detected" (SQLSTATE 40P01)로 실패하고 다른 쪽은 진행된다.
SELECT equipment_code FROM equipment WHERE equipment_code = 'ETCH-01' FOR UPDATE;

-- [5] 실패한 쪽 편집기
ROLLBACK;
-- [6] 진행된 쪽 편집기
COMMIT;
-- [7] 실패한 쪽에서 [1]~[3]의 자기 문장을 다시 실행 → 이번에는 성공 (= 프로그램의 재시도)
--     끝나면 COMMIT;

-- ---------------------------------------------------------------------
-- 실험 ② 같은 순서(ETCH-01 → ETCH-02)로 잠금 → 교착 없음, 대기만 발생
-- ---------------------------------------------------------------------
-- [1] 편집기 A
BEGIN;
SELECT equipment_code FROM equipment WHERE equipment_code = 'ETCH-01' FOR UPDATE;

-- [2] 편집기 B  → A가 ETCH-01을 잡고 있어서 여기서 대기
BEGIN;
SELECT equipment_code FROM equipment WHERE equipment_code = 'ETCH-01' FOR UPDATE;

-- [3] 편집기 A
SELECT equipment_code FROM equipment WHERE equipment_code = 'ETCH-02' FOR UPDATE;
COMMIT;

-- [4] 편집기 B  → A가 COMMIT하는 순간 [2]가 끝나고, 이어서 실행해도 오류 없음
SELECT equipment_code FROM equipment WHERE equipment_code = 'ETCH-02' FOR UPDATE;
COMMIT;

-- 결론: 모든 트랜잭션이 같은 순서로 잠그면 교착 상태가 생기지 않는다.
--       (이 시스템은 트랜잭션마다 장비 한 대만, 항상 "장비 → 예약" 순서로 잠근다.)
