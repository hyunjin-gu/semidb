#!/usr/bin/env bash
# 장면 5 — 중단·롤백
source "$(dirname "$0")/_lib.sh"
bash "$(dirname "$0")/reset.sh"
scene_title "장면 5. 중단·롤백"
STATE='P -f sql/check.sql -c "SELECT equipment_code, status FROM equipment WHERE equipment_code='"'ETCH-01'"'" -c "SELECT reservation_id, status, cancel_reason, cancelled_by_maintenance_id FROM reservation WHERE reservation_id IN (1593,1595) ORDER BY 1" -c "SELECT count(*) AS maintenance_rows FROM maintenance"'
step "실행 전 상태: check.sql + ETCH-01 + 1593·1595 예약" "$STATE" "(check.sql + ETCH-01 상태 + 1593·1595 예약 상태 조회)"
echo "${B}▶ 유지보수 등록 (COMMIT 전 10초 대기)${R}"
echo "${C}\$ EQ_USER=eng_park python src/app.py maint start ETCH-01 --type REPAIR --hours 120 --hold 10${R}"
read -r -p "  [Enter] 실행 " _ </dev/tty
echo "${Y}${B}>>> 지금 Ctrl+C를 누르세요 <<<${R}"
trap 'echo' INT
EQ_USER=eng_park app maint start ETCH-01 --type REPAIR --hours 120 --desc 중단시연 --hold 10
trap - INT; echo
step "Ctrl+C 후 DB 확인: 1단계와 같은 조회 (변화 없음)" "$STATE" "(실행 전과 같은 조회)"
echo "${B}▶ 강제 종료 버전: 같은 명령을 백그라운드로 실행 → 3초 뒤 kill -9 → 2초 뒤 같은 조회${R}"
echo "${C}\$ python src/app.py maint start ETCH-01 ... --hold 10 &  →  sleep 3; kill -9 \$PID; sleep 2${R}"
read -r -p "  [Enter] 실행 " _ </dev/tty
EQ_USER=eng_park python src/app.py maint start ETCH-01 --type REPAIR --hours 120 --desc 강제종료시연 --hold 10 &
PID=$!
sleep 3; echo "kill -9 $PID"; kill -9 $PID; wait $PID 2>/dev/null; sleep 2; echo
step "kill -9 후 DB 확인: 변화 없음" "$STATE" "(실행 전과 같은 조회)"
