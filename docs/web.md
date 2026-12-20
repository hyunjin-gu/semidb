# 웹 화면 보고서 (발표 문서 갱신용)

작성: 2026-12-17 · 각 절의 시험 로그는 작업 당시 기록(저장소에 포함하지 않음)이라 파일명만 적었다. **최종 시험 로그는 8절** (`logs/20261219_111040_demoenv_*`) · 스키마 변경 없음(테이블 8개 그대로), 웹 때문에 QRY-38~46만 추가.

## 1. 추가한 질의 (sql/queries.sql, QRY-38~46)
| QRY | 용도 | 쓰이는 화면 |
|---|---|---|
| 38 | 장비 이름·위치 수정 | /equipment/<code>/edit |
| 39 | 사용자 비활성화(행 유지) | /users/<login>/deactivate |
| 40 | 사용자 목록 검색(+전체 건수) | /users |
| 41 | 예약 목록 복합 검색·정렬·페이지 | /reservations |
| 42 | 세션 사용자 재확인(비활성 계정 즉시 차단) | 모든 요청 |
| 43 | 장비 종류 목록 | 검색·통계 드롭다운 |
| 44 | 장비 상세 | /equipment/<code> |
| 45 | 가동 대상(승인·가동 중) 예약 | /operations |
| 46 | 유지보수 목록 검색 | /maintenance |

```sql
-- QRY-38
UPDATE equipment SET name = $2, location = $3, updated_at = now()
WHERE equipment_id = $1 RETURNING equipment_code;

-- QRY-39 (조건부: 이미 비활성이면 0행 → StateError → ROLLBACK)
UPDATE app_user SET is_active = FALSE WHERE login_id = $1 AND is_active RETURNING user_id;

-- QRY-40
SELECT user_id, login_id, name, role, department, is_active, created_at, count(*) OVER () AS total
FROM app_user
WHERE ($1::text IS NULL OR login_id ILIKE '%'||$1||'%' OR name ILIKE '%'||$1||'%' OR department ILIKE '%'||$1||'%')
  AND ($2::text IS NULL OR role = $2)
ORDER BY login_id LIMIT $3::bigint OFFSET ($4::bigint - 1) * $3::bigint;

-- QRY-41 (장비·사용자·상태·기간 필터, 정렬 3종, 페이지)
SELECT r.reservation_id, e.equipment_code, r.user_id, u.login_id, u.name, r.start_at, r.end_at, r.status,
       r.purpose, r.cancel_reason, a.name AS reviewer,
       EXISTS (SELECT 1 FROM operation_log o WHERE o.reservation_id = r.reservation_id) AS has_log,
       count(*) OVER () AS total
FROM reservation r JOIN equipment e ON e.equipment_id = r.equipment_id
JOIN app_user u ON u.user_id = r.user_id LEFT JOIN app_user a ON a.user_id = r.reviewed_by
WHERE ($1::text IS NULL OR e.equipment_code = $1) AND ($2::int IS NULL OR r.user_id = $2)
  AND ($3::text IS NULL OR r.status = $3)
  AND ($4::timestamptz IS NULL OR r.start_at >= $4) AND ($5::timestamptz IS NULL OR r.start_at < $5)
ORDER BY CASE WHEN $6::text = 'start_asc' THEN r.start_at END ASC,
         CASE WHEN $6::text = 'start_desc' THEN r.start_at END DESC,
         CASE $6::text WHEN 'equipment' THEN e.equipment_code WHEN 'status' THEN r.status END,
         r.reservation_id DESC
LIMIT $7::bigint OFFSET ($8::bigint - 1) * $7::bigint;

-- QRY-42
SELECT user_id, login_id, name, role FROM app_user WHERE user_id = $1 AND is_active;

-- QRY-43
SELECT type_code, type_name FROM equipment_type ORDER BY type_code;

-- QRY-44
SELECT e.equipment_code, e.type_code, t.type_name, e.name, e.location, e.status, e.installed_at, e.updated_at
FROM equipment e JOIN equipment_type t ON t.type_code = e.type_code WHERE e.equipment_code = $1;

-- QRY-45
SELECT r.reservation_id, e.equipment_code, e.status AS equipment_status, r.user_id, u.login_id, u.name,
       r.start_at, r.end_at, r.purpose, o.started_at,
       (o.operation_id IS NULL AND e.status = 'IDLE'
        AND now() BETWEEN r.start_at - INTERVAL '15 minutes' AND r.end_at) AS can_start
FROM reservation r JOIN equipment e ON e.equipment_id = r.equipment_id
JOIN app_user u ON u.user_id = r.user_id LEFT JOIN operation_log o ON o.reservation_id = r.reservation_id
WHERE r.status = 'APPROVED' AND ($1::int IS NULL OR r.user_id = $1)
  AND (o.started_at IS NOT NULL OR r.end_at >= now())
ORDER BY (o.started_at IS NULL), r.start_at LIMIT $2;

-- QRY-46
SELECT m.maintenance_id, e.equipment_code, m.maint_type, m.description, u.name AS engineer,
       m.planned_start_at, m.planned_end_at, m.start_at, m.end_at, m.status, count(*) OVER () AS total
FROM maintenance m JOIN equipment e ON e.equipment_id = m.equipment_id JOIN app_user u ON u.user_id = m.engineer_id
WHERE ($1::text IS NULL OR e.equipment_code = $1) AND ($2::text IS NULL OR m.status = $2)
ORDER BY CASE m.status WHEN 'IN_PROGRESS' THEN 0 WHEN 'SCHEDULED' THEN 1 ELSE 2 END,
         m.planned_start_at DESC, m.maintenance_id DESC
LIMIT $3::bigint OFFSET ($4::bigint - 1) * $3::bigint;
```
기존 QRY(01~37)는 그대로 재사용한다. 웹과 CLI는 같은 `services.py`를 호출하므로 업무 규칙(잠금·권한·재시도)이 같다.

## 2. 화면 경로 표
| 경로 | 기능 | QRY | 권한 |
|---|---|---|---|
| /login, /logout (POST) | 로그인·로그아웃 | 01, 42 | 누구나 / 로그인 |
| /equipment | 종류·상태·검색어 복합 검색, 정렬, 페이지 | 02, 03, 43 | 로그인 |
| /equipment/new, /equipment/<code>/edit (POST) | 장비 등록, 이름·위치 수정 | 29, 05 / 29, 06, 38 | ADMIN |
| /equipment/<code>/status (POST) | IDLE↔DOWN 변경 + 이력 | 29, 06, 07, 08 | ENGINEER, ADMIN |
| /equipment/<code> | 상세·예정 예약·유지보수 이력·상태 이력 | 44, 16, 25, 26 | 로그인 |
| /reservations | 목록(상태·장비·기간 필터, 정렬, 페이지) | 41 | 로그인(전체는 ADMIN) |
| /reservations/new, /<id>/approve, /<id>/reject, /<id>/cancel (POST) | 신청, 승인, 반려, 취소 | 29, 06, 30, 09, 10, 11 / 29, 12, 13, 09, 14 / 29, 12, 33 / 29, 12, 15 | 로그인(자격) / ADMIN / ADMIN / 본인·ADMIN |
| /operations, /operations/<id>/start, /end (POST) | 가동 대기·이력, 가동 시작, 가동 종료 | 45, 20 / 29, 12, 13, 30, 17, 07, 08 / 29, 12, 13, 18, 19, 07, 08 | 로그인 / 예약 본인 / 본인·ADMIN |
| /maintenance, /new, /<id>/begin, /cancel, /done (POST) | 목록, 즉시 시작·예정 등록, 예정 시작, 예정 취소, 완료 | 46 / 21, 22, 34, 10 / 23, 35 / 23, 36 / 23, 24 | 로그인(변경은 ENGINEER) |
| /qualifications, /new (POST) | 자격 목록, 등록·갱신·정정 | 32, 43 / 37, 31 | 로그인 / ADMIN |
| /users, /<login>/deactivate (POST) | 사용자 검색, 비활성화 | 40 / 39 | ADMIN |
| /stats, /stats/usage.csv, /stats/monthly.csv | 기간·종류별 통계 표·막대그래프·CSV | 43, 27, 28 | ADMIN |

## 3. 과제 요구와 화면의 대응
| 과제 요구 | 해당 화면 |
|---|---|
| CRUD / 상태 변경 | 등록: 장비 `/equipment/new`, 예약 `/reservations/new`, 자격 `/qualifications/new`, 유지보수 `/maintenance/new` · 조회: 모든 목록·상세 · 수정: 장비 정보 `/equipment/<code>/edit` · 삭제 대신 비활성화·취소: `/users/<login>/deactivate`, `/reservations/<id>/cancel`, `/maintenance/<id>/cancel` · 상태 변경: 장비 IDLE↔DOWN, 예약 승인·반려·취소, 가동 시작·종료, 유지보수 시작·완료(이력 동시 기록) |
| 복합 검색·정렬·페이지 | `/equipment`(종류+상태+검색어, 정렬 code/type/status/location, 쪽당 20건), `/reservations`(장비+상태+기간, 정렬 3종), `/users`(검색어+역할), `/maintenance`(장비+상태), `/operations`(범위·장비·사용자) |
| 통계 화면 | `/stats`: 기간·장비 종류 선택 → 장비별 가동률 표·막대그래프(QRY-27), 월별·종류별 표·막대그래프(QRY-28), CSV 다운로드 |

## 4. 새 시험과 결과
### tests/test_web.py — 합계 87건: 통과 87, 실패 0
이번에 추가한 시험: 장비 검색 필터 조합 · 정렬 2가지(location, status를 DB의 ORDER BY와 대조) · 2페이지가 1페이지와 겹치지 않음(장비 22대 = 20 + 2) · 통계 QRY-27/28을 3개 기간에서 웹 CSV와 psql(PREPARE/EXECUTE로 queries.sql 문장 그대로)의 값을 비교 · 기간을 바꾸면 결과가 달라짐 · 웹 동시 신청 2건. 끝나면 `tests/reset.sh`로 시드 상태로 복원한다.

전체 목록:
1. 비로그인 → 로그인 화면
2. 틀린 비밀번호 거부
3. SQL 삽입 로그인 거부
4. 역할별 메뉴: OPERATOR에 통계 없음
5. OPERATOR 통계 접근 403
6. CSRF 토큰 없으면 거부
7. OPERATOR 장비 수정 거부
8. 외부 주소로 되돌아가지 않음
9. 장비 종류 검색
10. 장비 검색어 + 결과 없음
11. 범위를 넘은 쪽·이상한 값에도 표시
12. 장비 등록
13. 중복 코드 거부 + 입력값 유지
14. 장비 정보 수정
15. 상태 변경(ENGINEER)
16. RUNNING 수동 변경 거부
17. 장비 2페이지: 1페이지와 겹치지 않고 합이 전체(22)
18. 장비 정렬 code: 코드 오름차순
19. 장비 정렬 location: DB 정렬과 같음
20. 장비 정렬 status: DB 정렬과 같음
21. 장비 종류+상태+검색어 조합
22. 조합에 맞는 것이 없으면 안내
23. 예약 신청 → PENDING
24. 겹치는 예약 거부 + 입력값 유지
25. 12시간 초과 거부
26. 장비 DOWN이면 거부
27. 빈 목적 거부
28. OPERATOR 승인 거부
29. OPERATOR 전체 목록 403
30. OPERATOR 목록에는 본인 것만
31. ADMIN 대기 목록에 승인 버튼
32. 승인
33. 두 번째 승인 거부
34. 남의 예약 취소 거부
35. 본인 취소
36. 취소한 시간에 다시 신청 → 반려
37. 복합 검색 + 페이지
38. 기간 역전 오류
39. 통계: 종류 필터·그래프 자료
40. CSV = 업무 함수 결과
41. 통계 QRY-27 웹 = psql (2026-10-01~2026-10-31)
42. 통계 QRY-28 웹 = psql (2026-10-01~2026-10-31)
43. 통계 QRY-27 웹 = psql (2026-10-01~2026-12-15)
44. 통계 QRY-28 웹 = psql (2026-10-01~2026-12-15)
45. 통계 QRY-27 웹 = psql (2026-07-01~2026-09-30)
46. 통계 QRY-28 웹 = psql (2026-07-01~2026-09-30)
47. 통계: 기간을 바꾸면 결과가 달라짐
48. 통계: 월별 표 월 수가 기간에 따라 달라짐
49. 통계: 종류 필터 = 전체 표의 ETCH 행
50. 통계 기간이 없는 날짜면 오류
51. 장비 상세: 유지보수 이력·상태 이력
52. 없는 장비 상세 400
53. 승인 전 가동 거부
54. 남의 예약 가동 거부
55. 가동 시작 → 종료 폼 표시
56. 가동 중 유지보수 시작 거부
57. 가동 중 예약 취소 거부
58. 음수·문자 웨이퍼 거부
59. 잘못된 결과값 거부
60. 가동 종료
61. 두 번 종료 거부
62. 가동 이력 검색·페이지
63. ADMIN·OPERATOR 유지보수 등록 거부
64. 예정 등록 + 겹친 예약 자동 취소
65. 예정 구간 예약 거부
66. 예정끼리 겹침 거부 + 입력값 유지
67. 잘못된 시간 거부
68. 예정 시작
69. 진행 중 취소 거부
70. 완료
71. 예정 취소
72. 즉시 시작
73. 상태 필터
74. OPERATOR는 본인 자격만
75. 자격 등록
76. 자격 기간 겹침 거부
77. OPERATOR 자격 등록 거부
78. 만료 예정 조회
79. 사용자 화면은 ADMIN만
80. 사용자 검색
81. 본인 비활성화 거부
82. 비활성화
83. 비활성 사용자: 열린 세션 차단 + 로그인 거부
84. 이미 비활성이면 거부
85. 없는 주소 404
86. 웹 동시 신청 2건 → 성공 1·실패 1·DB 1행
87. 요청마다 연결 1개(동시 시험은 최대 2개), 모두 닫힘

### 동시성
- 웹: 스레드 2개가 같은 장비·같은 시간에 `POST /reservations/new` → 성공 1·실패 1·DB 1행(위 목록의 "웹 동시 신청" 항목, 통과). 장비 행 잠금 + EXCLUDE 제약으로 한 건만 저장된다.
- CLI `tests/concurrent_reserve.sh 5` (동시 연결 5개, 서버 규칙 5개 이하): 작업 당시 기록(저장소에 포함하지 않음, 파일명: `20261217_205102_concurrent_reserve.log`)
```
== ETCH-01 2027-01-17 03:00 ~ 2027-01-17 05:00 에 5개 동시 신청 (사용자: op_kim op_han, hold=2s)
성공 1, 실패 4, DB에 저장된 행 1
-- 실패 사유 요약
      4 [ERROR] 예약 #n(2027-01-17 03:00 ~ 2027-01-17 05:00, PENDING)와 시간이 겹칩니다 변경 사항 없음(ROLLBACK)
[PASS] 동시 5건 중 정확히 1건만 예약됨
rc=0
```

### 무결성 오류 시연 `sql/integrity_demo.sql` (작업 당시 기록(저장소에 포함하지 않음, 파일명: `20261217_205102_integrity_demo.log`))
```
psql:sql/integrity_demo.sql:4: ERROR:  23505: duplicate key value violates unique constraint "equipment_equipment_code_key"
psql:sql/integrity_demo.sql:7: ERROR:  23503: insert or update on table "equipment" violates foreign key constraint "equipment_type_code_fkey"
psql:sql/integrity_demo.sql:10: ERROR:  23503: insert or update on table "reservation" violates foreign key constraint "reservation_user_id_fkey"
psql:sql/integrity_demo.sql:12: ERROR:  23514: new row for relation "equipment" violates check constraint "equipment_status_check"
```
23505(중복 키), 23503(없는 FK: 장비 종류·사용자), 23514(CHECK). 네 문장 모두 오류로 끝나 행이 바뀌지 않는다.

### 기존 시험 재실행 (logs/)
| 시험 | 결과 |
|---|---|
| tests/run_all.sh | 명세 시험(run_spec_tests): 통과 15 / 실패 0 / 정합성 점검(check.sql)   : 통과 20 / 실패 0 |
| tests/test_v2.py | 합계 97건: 통과 97, 실패 0 |
| tests/test_web.py | 합계 87건: 통과 87, 실패 0 |
| tests/concurrent_reserve.sh 5 | 성공 1·실패 4·DB 1행, PASS |

## 5. 바뀐 파일
- 웹 작업으로 추가·변경(파일 수정 시각 기준; Git이 없어 diff는 없음): `web.py`, `services.py`, `templates/*.html`(13개), `sql/queries.sql`(QRY-38~46), `auth.py`·`equipment.py`·`qualification.py`·`reservation.py`·`operation.py`·`maintenance.py`·`report.py`(업무 로직은 `services.py`로, 파일에는 인자 해석·출력만), `tests/test_web.py`, `tests/reset.sh`, `sql/integrity_demo.sql`, `requirements.txt`, `.env.example`, `web_plan.md`
- 이번 마무리에서 추가: `tests/test_web.py`(검색·정렬·2페이지, 통계 psql 대조, 웹 동시성 추가), `README.md`(실행 안내), `make_submission.sh`(제출 zip), `web_report.md`, `logs/`(시험 로그)
- 그대로: `sql/schema.sql`(테이블 8개, `lab_note` 포함), `sql/seed.sql`
- 제출 zip: `./make_submission.sh`가 위 파일과 `static/`(있을 때)을 넣고 `.env`·`.pgpass`·`.venv`·`backup`을 제외한다. 필수 파일 누락과 비밀 파일 포함을 검사한다.

## 6. 1차 개선 (2026-12-18, 화면 사용성)
목표: 현장 작업자·관리자·엔지니어가 배우지 않고도 쓸 수 있는 화면. 업무 규칙·트랜잭션·잠금 순서·재시도(`services.py` 기존 함수), `schema.sql`, `seed.sql`은 바꾸지 않았다. POST + CSRF, 요청마다 DB 연결 1개, 127.0.0.1:15817은 그대로다.

### 6.1 점검에서 찾은 문제 (요약)
- Bootstrap·Chart.js를 CDN에서 불러와 CDN이 막히면 화면이 깨짐. 버튼 색과 크기가 9가지 넘게 섞임. 제목·주 버튼 위치가 화면마다 다름.
- 페이지 넘김: 표 아래 오른쪽 끝에 있고 건수는 왼쪽 끝. 처음/끝에서도 링크가 눌림. 가동 이력은 [이전][다음]만 있고, 자격 목록은 넘김 없음. 쪽 크기 선택은 장비 화면에만 있음. 범위를 넘은 쪽 처리가 화면마다 다름(마지막 쪽 또는 1쪽).
- 상태가 영어 코드(PENDING, IDLE…)로 보임. 오류 문구가 내부 문장 그대로라 다음에 할 일을 알 수 없음.
- 예약 신청 양식에 자격 없는 장비·고장 장비까지 모두 나옴. 시각은 분 단위 자유 입력이고 기본값이 없음.
- 행 동작([반려][취소])이 표 안에서 펼쳐져 행 높이가 바뀜. 가동 종료 양식이 표 마지막 열에 가로로 들어가 좁은 화면에서 넘침. 768px에서 가로 스크롤이 생김.
- 테스트: 장비 목록 기본 쪽 크기가 10으로 바뀌어 `test_web.py` 6건이 실패해 있었음(81/87).

### 6.2 바뀐 화면
| 화면 | 주소 | 바뀐 점 |
|---|---|---|
| 공통 틀 | 모든 화면 | 위쪽 메뉴(역할별) → 제목 + 오른쪽 주 버튼 1개 → 안내 메시지 → 본문. CSS·JS는 `static/`(app.css, app.js, chart.umd.js — SRI 해시 확인)만 사용. 버튼 3종(주 동작 채움 / 보조 테두리 / 위험 빨강), 높이 36px로 통일 |
| 목록 공통 | 장비·예약·가동 이력·유지보수·자격·사용자 | 매크로 하나(`_macros.html`의 `list_top`·`pager`·`sort_th`·`empty_row`). 표 위 오른쪽 "총 N건 중 a–b" + 한 페이지 개수(10/20/50, 바꾸면 1쪽). 표 바로 아래 가운데 « 처음 ‹ 이전 [현재 주변 5개] 다음 › 마지막 ». 끝에서는 비활성. 모든 링크에 검색어·필터·정렬·개수가 유지됨. 필터를 바꾸면 1쪽으로. 0·음수·문자·마지막보다 큰 쪽은 가까운 유효 쪽으로. 0건이면 넘김을 숨기고 "조건에 맞는 …이 없습니다. 필터 초기화" |
| 정렬 | 장비(코드·종류·이름·위치·상태), 예약(번호·장비·예약 시간·상태) | 표 제목을 누르면 오름/내림이 바뀌고 ▲▼ 표시(`aria-sort`) |
| 상태 표시 | 전체 | 한글 배지 + 색: 대기·승인·반려·완료·취소 / 대기중·가동중·수리중·고장 / 예정·진행중·완료 / 유효·만료. 역할·유지보수 유형도 한글로 |
| 메시지 | 전체 | `web_messages.py`: 서비스 예외 문구와 SQLSTATE(23P01·23505·23503·23514·22xxx·55P03·40P01)를 "무엇이 안 됐는지 + 다음에 할 일" 문장으로. 성공 메시지에 결과와 바로가기 링크. `[OK]`/`[ERROR] … 변경 사항 없음(ROLLBACK)` 형식은 유지 |
| 장비 | /equipment, /equipment/new, /equipment/<코드> | 행 동작은 맨 오른쪽 [예약][상세] 순서(고장·수리중은 [예약] 비활성). 등록은 별도 양식 화면(라벨 위, 제출 왼쪽 + 취소). 정보 수정·상태 변경은 상세 화면으로 옮김 |
| 예약 | /reservations, /reservations/new | 관리자 탭: 승인 대기(건수)·전체·내 예약. 행마다 [승인](한 번 클릭) [반려](확인 창 + 사유) [취소](확인 창 + 사유). 신청 양식은 지금 유효한 자격 종류의 장비만 보이고, 고장·수리중은 보이되 선택 불가 + 이유. 날짜 선택 + 30분 단위 시각, 기본값 다음 정각부터 2시간, 사용 시간 자동 표시 |
| 가동 | /operations, /operations/<예약>/end | [가동 시작]을 누를 수 없으면 이유 표시. 종료는 별도 양식(웨이퍼 수, 결과 정상/중단, 비고) |
| 유지보수 | /maintenance, /maintenance/new | 등록 양식에서 "예정 등록 / 지금 시작"을 고르면 예정 시각 칸이 보이거나 숨음. [예정 취소]는 확인 창 |
| 자격·사용자·통계 | /qualifications(/new), /users, /stats | 자격 등록은 별도 양식. 자격 목록에 넘김 추가. 비활성화는 확인 창. 통계는 로컬 Chart.js |
| 768px 이하 | 전체 | 표를 행마다 카드형(열 이름: 값)으로 바꿔 가로 스크롤 없이. 양식은 한 열 |

실패한 POST는 입력값을 채운 양식 화면으로 돌아간다(등록 양식이 따로 있는 5개: 장비·예약·유지보수·자격 등록, 가동 종료).

### 6.3 새 질의 (읽기 전용, `sql/queries.sql`)
| 번호 | 내용 | 사용 (`services.py` 새 읽기 함수) |
|---|---|---|
| QRY-47 | 장비 검색 — 정렬 열 + 오름/내림 | `search_equipment_sorted` (건수는 기존 QRY-03) |
| QRY-48 | 예약 목록 검색 — 정렬 열 + 오름/내림, total | `search_reservations_sorted` |
| QRY-49 | 사용 이력 건수(QRY-20과 같은 조건) | `count_usage_history` |
| QRY-50 | 신청 양식 장비 목록(사용자가 오늘 유효한 자격을 가진 종류, 상태 포함) | `list_reservable_equipment` |

값은 모두 매개변수로 넘긴다. 기존 QRY-01~46과 기존 서비스 함수는 바꾸지 않았다(CLI는 그대로 QRY-02·41을 쓴다).

### 6.4 시험 결과 (logs/)
| 시험 | 변경 전 (작업 당시 기록(저장소에 포함하지 않음, 파일명: `20261218_095703_before_*`)) | 변경 후 (작업 당시 기록(저장소에 포함하지 않음, 파일명: `20261218_101446_after_*`)) |
|---|---|---|
| tests/run_all.sh | 명세 15/15, 정합성 20/20 | 명세 15/15, 정합성 20/20 |
| tests/test_v2.py | 97/97 | 97/97 |
| tests/test_web.py | 81/87 (쪽 크기 기본값 불일치 6건) | **128/128** |
| tests/concurrent_reserve.sh | — | 동시 10건 중 1건만 예약, PASS |
| tests/check_consistency.py | 불일치 2 | 불일치 2 (아래 참고) |

- test_web.py에 41건 추가: 쪽 번호 보정(99·0·-5·문자·소수·빈 값·잘못된 쪽 크기·예약 999999쪽), 넘김 모양(처음/끝 비활성, 현재 주변 5개, 표 바로 아래), 필터·정렬·개수 유지(넘김 링크·정렬 제목·개수 선택·검색 양식), 0건 안내, 표 제목 정렬(이름 내림차순 = DB, 예약 번호 오름차순), 오류 문구(SQLSTATE 7종, 동시 신청, 잠금 실패, 예약 겹침 예문, 자격), 조사, 신청 양식(자격 종류만, 고장·수리중 선택 불가, 기본 시각, 날짜·시각 나눠 보내기, 빈 시각 + 입력값 유지), 승인 대기 버튼, 한글 배지.
- 기존 test_web.py 기대 문자열 14곳을 새 한글 문구로 바꿨다(예: `"PENDING만"` → `"대기 중인 예약만"`, `"IDLE → DOWN"` → `"대기중 → 고장"`, `"2 페이지"` → 현재 쪽 표시). 검사하는 동작은 그대로다.
- check_consistency.py: QRY 번호 검사를 01~50으로 바꿨다. 남은 불일치 2건은 `docs/` 명세 xlsx에 QRY-38~50이 반영되지 않은 것으로, 변경 전부터 있었다(문서는 이번 범위 밖).
- 서버에 브라우저가 없어 1280px·768px 화면은 캡처로 확인하지 못했다. CSS 기준으로만 맞췄다(900px 이하에서 카드형 표).

### 6.5 바뀐 파일
- 새로 만든 파일: `web_messages.py`, `static/app.css`, `static/app.js`, `static/chart.umd.js`, `templates/equipment_new.html`, `reservation_new.html`, `operation_end.html`, `maintenance_new.html`, `qualification_new.html`
- 수정한 파일: `web.py`(페이지 넘김·정렬·양식 화면·메시지), `services.py`(끝에 읽기 함수 4개만 추가), `sql/queries.sql`(QRY-47~50), `templates/`의 기존 화면 전부, `tests/test_web.py`, `tests/check_consistency.py`
- 삭제한 파일: `templates/_equipment_forms.html`(장비 상세로 합침)
- 변경 전 사본: `backup/web_before_ui1_*/`

### 6.6 신청 화면 일정 막대 (1차 개선 추가)
- **화면** (`/reservations/new`): 신청 양식 바로 위에 선택한 장비의 그날 일정 막대가 있다. 08:00~22:00을 30분 칸 28개로 나눈다. 대기 = 연한 파랑, 승인 = 진한 파랑, 수리(예정·진행) = 주황 빗금, 빈 시간 = 흰색. 지금 고른 시간 칸은 아래쪽에 검은 띠로 표시한다. 막대 아래에 범례(대기 / 승인 / 수리 / 비어 있음)가 있다.
- **마우스 올림**: "10:00~12:00 승인됨"처럼 시간과 상태가 보인다. 본인 것은 "(내 예약)"으로 표시하고, 다른 사람 이름은 관리자에게만 보인다(서버가 JSON에서부터 빼고 보낸다).
- **동작**: 장비나 시작 날짜를 바꾸면 바로 다시 읽는다. 빈칸을 누르면 시작이 그 칸, 종료가 +2시간(그 사이 다음 일정이 있으면 그 직전까지)으로 채워진다. 지난 시간 칸은 누를 수 없다. 고른 시간이 기존 일정과 겹치면 시간 칸에 빨간 테두리를 두르고 "이 시간은 이미 예약되어 있습니다 (…)"를 띄운다.
- **안내일 뿐이다**: 제출하면 기존 `create_reservation`(잠금 + QRY-09/10)과 EXCLUDE 제약이 최종 판단한다. JS가 꺼져 있으면 막대 영역은 `hidden` 상태로 남고 양식은 그대로 동작한다.
- **JSON 경로**: `GET /reservations/schedule?code=장비&date=YYYY-MM-DD` (읽기 전용, POST 없음)
  - 로그인 필수: 로그인하지 않으면 401 JSON, 장비·날짜가 잘못되면 400 JSON(한글 안내).
  - 기간은 그날 00:00 ~ 다음 날 24:00이다. 자정을 넘는 신청의 겹침 확인용이고, 막대는 08~22시만 그린다.
  - 반환: `items[] = {kind, id, status, label, start, end(진행 중 + 예정 종료 지남이면 null), mine, who}`, 시각은 서울 시각.
- **새 질의**: **QRY-51** 장비의 기간 일정(대기·승인 예약 + 예정·진행 유지보수 차단 구간; 유지보수 구간 정의는 QRY-09와 같음). `services.get_day_schedule`(읽기 함수, 끝에 추가)에서 쓰고, 이름 숨김도 이 함수가 한다.
- **바뀐 파일**: `sql/queries.sql`(QRY-51), `services.py`(`get_day_schedule` 추가), `web.py`(`reservation_schedule`), `templates/reservation_new.html`, `static/app.js`·`app.css`, `tests/test_web.py`, `tests/check_consistency.py`(QRY-01~51)
- **시험** (작업 당시 기록(저장소에 포함하지 않음, 파일명: `20261218_102257_sched_*`)): run_all 명세 15/15·정합성 20/20, test_v2 97/97, **test_web 142/142**(일정 막대 14건 추가: 401·400 응답, 반환 구간 = DB 직접 질의, 시각·상태 문구, 작업자·엔지니어에게 다른 사람 이름 숨김, 관리자에게는 보임, 다른 날짜와 섞이지 않음, JS 없을 때 숨김, 겹치는 제출은 서버가 거부, POST 불가), 동시 예약 PASS, check_consistency는 docs xlsx 불일치 2건만(이전과 같음)
  - `check()`가 정수를 결과에 더해 합계가 틀어지던 문제를 `bool()`로 고쳤다.
- **참고**: 막대의 "지난 시간" 판단과 시각 계산은 브라우저 시계를 쓴다. 서울 시간대가 아닌 PC에서는 지난 시간 표시가 어긋날 수 있다(신청 판단에는 영향 없음).

### 6.7 엑셀 일괄 등록 (관리자)
- **화면 흐름**
  1. `/equipment` [엑셀로 일괄 등록](관리자만)
  2. `/equipment/import` 업로드 + [양식 내려받기]
  3. 미리보기 `POST /equipment/import/preview`: 행마다 정상(초록)/오류(빨강 + 이유)를 표시하고, 맨 위에 "총 N행 중 정상 a행, 오류 b행"을 보여 준다.
  4. 오류가 있으면 [N대 등록]을 비활성화하고 "오류를 고친 파일을 다시 올려 주세요"와 [오류 행만 내려받기](오류 이유 열 포함)를 보여 준다. 오류가 없으면 [N대 등록]을 누를 수 있다.
  5. `POST /equipment/import/commit`: 트랜잭션 하나로 등록한 뒤 결과 화면에 등록된 장비 목록과 [장비 현황 보기]를 보여 준다.
- **양식 열**: 장비 코드, 장비 종류 코드, 초기 상태(비우면 대기; 대기·고장만), **이름, 위치, 설치일**
  - 뒤의 세 열을 추가한 이유: `equipment`의 `name`·`location`·`installed_at`이 NOT NULL이고, 한 대 등록과 같은 INSERT(QRY-05)를 쓰기 때문이다.
  - 첫 행은 제목이다. 예시 2행(SAMPLE-01·02)이 들어 있고, 지우지 않고 올리면 "예시 행"이라는 오류로 알린다.
  - xlsx는 둘째 시트 "안내"에 적는 법이 있다.
- **확인하는 오류**:
  - 이미 있는 장비 코드입니다
  - 없는 장비 종류입니다(CMP, CVD, ETCH, LITHO, PVD 중에서 고르세요)
  - 허용되지 않는 상태입니다
  - 파일 안에서 같은 코드가 두 번 나옵니다(n행과 같음)
  - 빈 칸이 있습니다(열 이름)
  - 길이·설치일 형식
  - 파일 단위: 1MB 초과, 500행 초과, xlsx·csv 아님, 제목 행 불일치, UTF-8 아님, 깨진 xlsx, 빈 파일
- **트랜잭션·규칙**:
  - 전체를 `db.run_transaction` 하나로 처리하고 QRY-29로 시작한다.
  - 한 대마다 QRY-05(`register_equipment`와 같은 INSERT)를 쓴다. 초기 상태가 고장이면 `change_equipment_status`와 같은 `_set_status`(QRY-07 조건부 변경 + QRY-08 이력)로 IDLE→DOWN을 기록한다(BR-8).
  - 등록 직전에 미리보기 확인을 다시 한다. 그 사이 같은 코드가 생겼으면 아무것도 하지 않고 "3행(BULK-12): 이미 있는 장비 코드입니다"처럼 알린다.
  - 다시 확인한 뒤에도 DB 제약(UNIQUE·FK·CHECK)에 걸리면 전부 ROLLBACK하고 "n행(코드): 그 사이 다른 사람이 같은 장비 코드를 등록했습니다…"처럼 그 행을 알린다.
  - 40P01·55P03은 기존처럼 재시도한다. 기존 `services.py` 함수와 schema·seed는 바꾸지 않았다.
- **보안·제한**:
  - 관리자만 쓸 수 있다(`login_required("ADMIN")` + 업무 함수의 `require_role`). 모든 POST는 CSRF를 거친다.
  - 요청 크기 한도는 기본 64KB를 유지하고, 이 세 경로만 3MB로 올렸다. 파일 1MB는 업무 함수가 검사하고, 3MB를 넘는 요청은 413 대신 안내 문장을 보여 준다.
  - 미리보기 행은 화면의 숨은 칸으로 돌려받고, 서버가 등록 때 다시 확인한다.
  - 내려받는 xlsx·csv는 `=`·`+`·`-`·`@`로 시작해도 수식이 되지 않게 글자로 쓴다.
- **xlsx 지원**: 서버 venv에 openpyxl 3.1.5가 있어 .xlsx와 .csv(UTF-8)를 모두 받는다(`requirements.txt`에 openpyxl·et_xmlfile 추가). openpyxl이 없으면 자동으로 CSV만 받고, 업로드 화면에 그 안내가 나온다.
- **새 함수** (`services.py` 끝에 추가): `parse_equipment_file`, `preview_equipment_import`, `import_equipment`, `equipment_import_file`
- **새 경로** (`web.py`): `equipment_import`, `equipment_import_template`, `equipment_import_preview`, `equipment_import_commit`, `equipment_import_errors`
- **새 질의**: **QRY-52** 파일의 장비 코드 중 이미 등록된 것(`= ANY($1::text[])`, 읽기 전용)
- **새 화면**: `templates/equipment_import.html`, `equipment_import_preview.html`, `equipment_import_done.html`
- **시연 파일** (`docs/samples/`)
  - `equipment_import_ok.xlsx`/`.csv`: 정상 5대(ETCH-04, CVD-04, PVD-03, CMP-03(고장), LITHO-03)
  - `equipment_import_errors.xlsx`/`.csv`: 정상 1행 + 오류 유형별 1행(이미 있는 코드 ETCH-01, 없는 종류 DIFF, 상태 '가동중', 파일 안 중복 PVD-04 ×2, 빈 위치)
- **시험** (작업 당시 기록(저장소에 포함하지 않음, 파일명: `20261218_103340_import_*`))
  - run_all 명세 15/15·정합성 20/20, test_v2 97/97, 동시 예약 PASS, check_consistency는 docs xlsx 불일치 2건만(이전과 같음)
  - **test_web 179/179**(일괄 등록 37건 추가)
    - 권한: 비로그인, 작업자·엔지니어 거부, 업무 함수의 직접 거부, CSRF
    - 양식: 내려받기, 예시 행
    - 정상 파일: 미리보기 단계에서는 등록되지 않음, 5대 등록, 고장 상태 + 이력
    - 오류 파일: 유형별 문구, [등록] 비활성, 강제로 보내도 0대, 오류 행 파일
    - 수식이 되지 않는지
    - 제한: 500행은 받고 501행은 거부, 1MB 초과, 3MB 초과(413), 형식·제목·인코딩·깨진 xlsx·빈 파일
    - 롤백: 등록 직전 다시 확인, DB UNIQUE 경합 중간 행 실패 시 전체 ROLLBACK(장비 수 비교), `fail_at=row4` 강제 오류 시 장비·이력 모두 ROLLBACK
- **reset.sh 확인** (작업 당시 기록(저장소에 포함하지 않음, 파일명: `20261218_103340_import_reset_check.log`)): `test_web.py --keep` 직후 장비 29대(시험 장비 17대)였고, `tests/reset.sh` 뒤 시드 12대만 남는다. `lab_note`(2행)는 그대로다.

## 7. 2차 개선 (2026-12-19): 역할별 첫 화면 · 장비 현황판 · 예약 시간표
1차의 공통 틀과 규칙을 그대로 따른다.
- `services.py`: 기존 함수는 바꾸지 않았다(새 읽기 함수만 끝에 추가).
- `schema.sql`·`seed.sql`: 그대로다.
- 웹: POST + CSRF, 요청마다 연결 1개, 127.0.0.1:15817을 유지한다.
- CSS·JS는 `static/`만 쓴다.

### 7.1 화면
| 화면 | 주소 | 내용 |
|---|---|---|
| 역할별 첫 화면 | `/home` (로그인 직후, `/`도 여기로) | **작업자**: 오늘·내일 내 예약(상태 배지), 내 자격과 만료일(30일 안에 만료되면 노란 줄 + "곧 만료"), 주 버튼 [새 예약]. **관리자**: 승인 대기 N건(행마다 [승인] 바로 / [반려] 확인 창 + 사유, 처리 뒤 첫 화면으로 돌아옴), 지금 가동 중인 장비(사용자·시작·예약 종료), 30일 안에 만료되는 자격. **엔지니어**: 진행 중·예정된 수리([시작]·[완료]), 고장 장비([수리 등록]·[상세]), 주 버튼 [수리 등록] |
| 수리 등록 미리보기 | `/maintenance/new` | 장비·방법(예정/지금)·시작·예상 시간을 바꾸면 등록 전에 "이 시간(…)에 겹치는 예약 N건이 자동 취소됩니다: #…"를 보여 준다. 가동을 시작한 예약과 겹치면 "…과 겹쳐 지금은 등록되지 않습니다"(빨강). JS가 꺼져 있으면 숨기고, 등록은 그대로 된다 |
| 장비 현황판 | `/board` | 장비 카드 격자(`auto-fill`, 최소 220px): 코드·종류·위치·상태 배지. 왼쪽 띠 색은 대기 초록·가동 파랑·수리 주황·고장 빨강이다. 아래 줄: 가동중이면 지금 사용자(~예약 종료), 수리중이면 예정 종료, 대기중이면 다음 예약 시각·상태. 종류 필터, 상태별 대수. 카드를 누르면 장비 상세 |
| 장비 상세 | `/equipment/<코드>` | "오늘 일정"(그날의 대기·승인 예약과 예정·진행 수리) 절을 추가했다. 상태 변경 이력은 기존대로 |
| 예약 시간표 | `/timetable?date=&type=` | 행 = 장비, 열 = 08:00~22:00 30분 칸 28개. 대기는 연한 파랑, 승인은 진한 파랑, 수리는 주황 빗금, 지난 시간·신청 불가는 회색. 칸에 마우스를 올리면 "13:00~14:00 승인됨"처럼 보인다. 흰 칸을 누르면 `/reservations/new?code=…&start=…&end=…`로 가서 양식이 채워진다. 종료는 +2시간이지만 다음 일정이 먼저 오면 그 직전까지다. 자격 없는 장비 행은 회색 + "자격 필요"이고 링크가 없다. 고장·수리중 장비는 "… — 신청 불가". [‹ 이전날] [오늘] [다음날 ›], 날짜 선택, 종류 필터(이동해도 유지). 보여 주기만 하며 신청은 기존 `create_reservation`·DB 제약이 판단한다 |

- 이름 공개 규칙(일정 막대와 같음): 다른 사람의 이름은 관리자에게만 보인다. 본인 것은 "나"·"내 예약"으로 표시한다. 현황판의 "지금 사용자"도 작업자·엔지니어에게는 "다른 작업자"로 보인다.
- 메뉴에 홈·현황판·시간표를 추가했다(역할 구분 없음).

### 7.2 새 경로·함수·질의
- 경로 (`web.py`):
  - `dashboard`(`/home`), `board`(`/board`), `timetable`(`/timetable`)
  - `maintenance_preview`(`GET /maintenance/preview`, 읽기 전용 JSON): 로그인 필수(401), ENGINEER·ADMIN만(403), 잘못된 시간·날짜는 400
  - `reservation_new`: 주소의 `start`·`end`(YYYY-MM-DDTHH:MM)로 양식을 미리 채운다
- 함수 (`services.py` 끝에 추가): `preview_maintenance_cancel`, `get_equipment_board`, `get_timetable`, `_visible_name`
- 질의: **QRY-53** 유지보수 미리보기(겹치는 대기·승인 예약 + 가동 기록 여부; QRY-22·QRY-10과 같은 조건), **QRY-54** 장비 현황판(장비·지금 사용자·진행 중 수리·다음 예약, LATERAL), **QRY-55** 예약 시간표(모든 장비의 기간 일정, QRY-51과 같은 구간 정의)

### 7.3 queries.sql에 추가한 질의 정리 (모두 읽기 전용, 값은 매개변수)
| 번호 | 내용 | 쓰는 곳 |
|---|---|---|
| QRY-47 | 장비 검색 — 정렬 열 + 오름/내림 | 장비 목록 |
| QRY-48 | 예약 목록 검색 — 정렬 열 + 오름/내림, total | 예약 목록, 첫 화면(내 예약·승인 대기) |
| QRY-49 | 사용 이력 건수 | 가동 이력 페이지 넘김 |
| QRY-50 | 오늘 유효한 자격 종류의 장비 | 신청 양식, 시간표("자격 필요") |
| QRY-51 | 한 장비의 기간 일정 | 신청 화면 일정 막대, 장비 상세 오늘 일정 |
| QRY-52 | 이미 등록된 장비 코드 (`= ANY`) | 엑셀 일괄 등록 미리보기 |
| QRY-53 | 유지보수 자동 취소 미리보기 | 수리 등록 화면 |
| QRY-54 | 장비 현황판 | 현황판, 관리자·엔지니어 첫 화면, 시간표 행 |
| QRY-55 | 모든 장비의 기간 일정 | 예약 시간표 |

### 7.4 캡처용 시나리오 데이터
`demo/capture_scenario.py`
- 오늘·내일 기준으로 데이터를 넣는다. 모든 변경은 업무 함수를 거치고, SQL과 비밀번호는 없다. 규칙에 걸리는 단계는 [SKIP]으로 알린다.
- 넣는 것:
  - op_kim: 오늘 ETCH-01 대기, 내일 ETCH-03 승인, ETCH-02 지금 가동 중
  - 내일 ETCH-01: op_han 승인 10:00 · 대기 14:00
  - 내일 CVD-01 대기, 내일 CVD-03 15:00 승인(수리 미리보기용)
  - LITHO-02 고장, CMP-01 내일 13:00 예방 정비 예정
  - op_kim에게 20일 뒤 만료되는 자격
- 되돌리기는 `tests/reset.sh`이다(작업 당시 기록(저장소에 포함하지 않음, 파일명: `20261219_092006_ui2_scenario_reset.log`)). 넣은 뒤 예약 1604·유지보수 38·자격 13이었고, reset 뒤 시드 1597·37·12, 가동 중 0이 된다.

### 7.5 시험
| 시험 | 작업 전 (작업 당시 기록(저장소에 포함하지 않음, 파일명: `20261219_091225_before2_*`)) | 작업 후 (작업 당시 기록(저장소에 포함하지 않음, 파일명: `20261219_092006_ui2_*`)) |
|---|---|---|
| tests/run_all.sh | 명세 15/15, 정합성 20/20 | 명세 15/15, 정합성 20/20 |
| tests/test_env.py | 11/11 | 11/11 |
| tests/test_v2.py | 97/97 | 97/97 |
| tests/test_web.py | 179/179 | **219/219** (+40) |
| tests/concurrent_reserve.sh | PASS | PASS |
| tests/check_consistency.py | 불일치 2 (docs xlsx) | 불일치 2 (같음, QRY 번호 검사는 01~55로) |

추가한 시험:
- 첫 화면 접근 권한: 비로그인은 로그인 화면으로, 로그인 직후 `/home`으로 간다. 역할별로 보이는 영역과 숨는 영역(작업자에게 승인·수리 없음, 엔지니어에게 승인 없음)을 확인한다.
- 첫 화면 내용: 작업자의 오늘·내일 예약 = DB, 승인 대기 건수 = DB, 행마다 [승인]·[반려], 첫 화면에서 승인하면 DB가 APPROVED, 고장 장비 = DB, 30일 안 만료 강조(작업자·관리자).
- 현황판: 모든 카드의 상태 = DB, 색 클래스, 종류 필터, 지금 사용자(관리자는 이름 / 본인은 "나" / 다른 작업자에게는 숨김), 다음 예약 시각, 카드 → 상세의 오늘 일정.
- 시간표:
  - 28칸, 대기·승인 색
  - 빈칸 링크 값: 08·09시 → 10:00 직전, 12시 → 13:00 직전, 14시 → +2시간
  - 모든 링크 구간이 DB에서 비어 있음(직접 질의로 대조)
  - 자격 없는 행 = "자격 필요" + 링크 없음(DB 자격과 대조), 고장 행은 신청 불가
  - 이전·다음·오늘, 종류 필터 유지, 지난 날짜는 링크 없음, 이름 숨김
  - 링크를 따라가면 양식에 장비·날짜·시각이 채워짐, 겹치는 신청은 여전히 거부
- 수리 미리보기: 401·403·400(0·nan·inf·문자·없는 날짜), 가동 중 예약은 blocked, 미리보기의 자동 취소 예약 = DB = 실제 등록 뒤 자동 취소된 예약.

## 8. 최종 시험 로그 (저장소 `logs/`, `docs/results/`)
앞 절들의 시험 결과는 그 시점의 실행이고, 그 로그는 작업 당시 기록이라 저장소에 포함하지 않았다(앞 절에는 파일명만 적었다). 제출 저장소에는 최종 실행 한 세트만 둔다.

| 시험 | 결과 | 로그 |
|---|---|---|
| tests/run_all.sh (명세 시험 + 정합성 점검) | 명세 15/15, check.sql 20/20 | `logs/20261219_111909_specfix_run_all.log`, `docs/results/20261219_111910_test_log.txt` (출력 경로를 상대 경로로 고친 뒤 다시 실행) |
| tests/test_v2.py | 97/97 | `logs/20261219_111040_demoenv_test_v2.log` |
| tests/test_web.py | 219/219 | `logs/20261219_111040_demoenv_test_web.log` |
| tests/test_env.py | 21/21 | `logs/20261219_111040_demoenv_test_env.log` |
| tests/concurrent_reserve.sh 10 | 1건만 성공, PASS | `logs/20261219_111040_demoenv_concurrent_reserve.log` |
| tests/interrupt_rollback.sh | Ctrl-C·오류 주입 모두 ROLLBACK, PASS | `logs/20261219_111040_demoenv_interrupt_rollback.log` |
| tests/check_consistency.py | 83/83 | `logs/20261219_111040_demoenv_check_consistency.log` |
| 시연 장면 1·2·3 (EQ_PASSWORD는 .env에서) | 완료 | `logs/20261219_111040_demoenv_demo_scene{1,2,3}.log` |
| 시연 장면 4-1 명령(동시 예약) | A 성공, B 잠금 대기 → 겹침으로 거부 | `logs/20261219_105917_restructured_demo_scene4_1.log` |
| 빈 스키마에서 schema.sql → seed.sql | 오류 0, 행 수 = 시드 | `logs/20261219_105917_restructured_empty_schema.log` |
| README 실행 명령(src/ 경로) | 확인 | `logs/20261219_105917_restructured_readme_commands.log` |

시연 장면 5(`demo/scene5.sh`)는 사람이 10초 대기 중 Ctrl+C를 눌러야 해서 자동 실행 로그가 없다. 같은 중단·롤백은 `tests/interrupt_rollback.sh`가 자동으로 확인한다.
