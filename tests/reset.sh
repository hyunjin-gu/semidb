#!/usr/bin/env bash
# DB를 시드 상태로 되돌린다 (schema.sql → seed.sql). 시험·시연 뒤에 실행.
set -eu
cd "$(dirname "$0")/.."
source tests/pg_env.sh || exit 1   # 접속 정보: .env / PG* 환경변수
for f in schema seed; do
  psql -X -v ON_ERROR_STOP=1 -q -f "sql/$f.sql" >/dev/null 2>&1 || { echo "초기화 실패: $f.sql"; exit 1; }
done
echo "초기화 완료"
