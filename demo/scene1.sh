#!/usr/bin/env bash
# 장면 1 — 환경 재현
source "$(dirname "$0")/_lib.sh"
scene_title "장면 1. 환경 재현"
step "접속 정보는 .env에 분리 (키 이름만 표시, 값은 가림)" 'sed -E "/^[[:space:]]*(#|$)/d; s/=.*/=(값 가림)/" .env'
step "schema.sql: 테이블 8개·제약조건·인덱스 생성" 'P -f sql/schema.sql'
step "seed.sql: 고정 난수 시드로 같은 가상 데이터 입력" 'P -f sql/seed.sql'
step "테이블 목록" 'P -c "\dt"'
step "테이블별 행 수" "P -c \"SELECT 'app_user' t, count(*) FROM app_user UNION ALL SELECT 'equipment', count(*) FROM equipment UNION ALL SELECT 'equipment_status_history', count(*) FROM equipment_status_history UNION ALL SELECT 'operator_qualification', count(*) FROM operator_qualification UNION ALL SELECT 'reservation', count(*) FROM reservation UNION ALL SELECT 'operation_log', count(*) FROM operation_log UNION ALL SELECT 'maintenance', count(*) FROM maintenance UNION ALL SELECT 'equipment_type', count(*) FROM equipment_type ORDER BY 1\"" 
step "정합성 점검 (모든 result가 OK여야 함)" 'P -f sql/check.sql'
