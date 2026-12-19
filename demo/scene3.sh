#!/usr/bin/env bash
# 장면 3 — 잘못된 입력 (6~9는 오류가 나도 계속 진행)
source "$(dirname "$0")/_lib.sh"
bash "$(dirname "$0")/reset.sh"
scene_title "장면 3. 잘못된 입력"
F="$(TZ=Asia/Seoul date -d '+2 days 09:00' '+%Y-%m-%d %H:%M')"
T1="$(TZ=Asia/Seoul date -d '+2 days 11:00' '+%Y-%m-%d %H:%M')"
T0="$(TZ=Asia/Seoul date -d '+2 days 08:00' '+%Y-%m-%d %H:%M')"
INJ="x' OR '1'='1"
CNT='P -c "SELECT count(*) AS reservation_rows FROM reservation"'
step "실행 전 reservation 행 수" "$CNT"
step "종료 < 시작 예약 → 거부" "EQ_USER=op_kim app reserve create ETCH-02 --from \"$F\" --to \"$T0\" --purpose 오류시연"
step "고장(DOWN) 장비 PVD-02 예약 → 거부" "EQ_USER=op_kim app reserve create PVD-02 --from \"$F\" --to \"$T1\" --purpose 오류시연"
step "자격 없는 op_jung이 PVD-01 예약 → 거부" "EQ_USER=op_jung app reserve create PVD-01 --from \"$F\" --to \"$T1\" --purpose 오류시연"
step "SQL 인젝션 문자열 검색 → 0건" "EQ_USER=op_kim app equip list --keyword \"\$INJ\"" "EQ_USER=op_kim app equip list --keyword \"x' OR '1'='1\""
step "앱을 거치지 않고 psql로 직접 겹치는 예약 INSERT → ex_reservation_no_overlap 위반" \
 "P -c \"INSERT INTO reservation (equipment_id, user_id, start_at, end_at, purpose) SELECT equipment_id, 6, '2026-12-21 10:00+09', '2026-12-21 11:00+09', '직접 입력' FROM equipment WHERE equipment_code = 'ETCH-01'\""
step "다른 장비의 유지보수를 취소 원인으로 지정 → fk_reservation_cancel_maintenance 위반" \
 "P -c \"UPDATE reservation SET status='CANCELLED', cancel_reason='테스트', cancelled_by_maintenance_id = (SELECT m.maintenance_id FROM maintenance m JOIN equipment e USING (equipment_id) WHERE e.equipment_code='CVD-02' LIMIT 1) WHERE reservation_id = 1593\""
step "취소 주체 없이 취소 → ck_reservation_cancel_actor 위반" \
 "P -c \"UPDATE reservation SET status='CANCELLED', cancel_reason='테스트' WHERE reservation_id = 1593\""
step "승인자 없이 승인 → ck_reservation_review 위반 (1595 = 대기 예약)" \
 "P -c \"UPDATE reservation SET status='APPROVED' WHERE reservation_id = 1595\""
step "실행 후 reservation 행 수 (변화 없음)" "$CNT"
