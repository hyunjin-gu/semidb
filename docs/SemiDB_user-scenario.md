# 사용자 시나리오 — 반도체 제조장비 예약 및 운영 관리 시스템

| 항목 | 내용 |
|---|---|
| 팀명 | {SemiDB} |
| 제출일 | 2026-12-20 |
| 문서 버전 | v2 (2026-12-16 설계 변경 반영) |

## 1. 프로젝트 개요

반도체 제조장비는 생산 공장뿐 아니라 대학과 연구기관의 연구·교육에도 쓰인다. 식각·증착 장비를 여러 연구실에 배정하는 대학 공동기기센터에서는 예약표가 비어 있어도 곧바로 장비를 배정할 수 없다. 장비 목록과 예약표는 엑셀에 있고 신청은 메신저로 받는 상황을 가정하면, 담당자는 신청이 들어올 때마다 이용 자격과 점검 일정까지 별도로 대조해야 한다. SemiDB는 이러한 확인을 예약 절차 안에서 처리하도록 설계한 시스템이다.

센터는 보유 장비 명단을 지원 양식에 맞춰 일괄 등록하는 것으로 시작한다. 연구원은 실험에 필요한 장비와 시간을 찾아 신청하고, 운영 담당자는 접수된 요청을 검토해 승인한다. 이용이 끝나면 담당자는 승인 내역과 실제 가동 기록을 함께 확인한다. 같은 장비의 겹치는 시간에 두 신청이 들어오면 한 건만 승인 대기로 남아, 담당자가 두 팀의 일정을 사후에 다시 조율하는 상황을 피할 수 있다.

ZEUS가 외부 이용자에게 공동활용장비를 찾고 신청할 창구를 제공한다면, 이 시나리오는 센터 안에서 담당자가 장비를 배정하고 사용 이력을 남기는 업무에 초점을 둔다. 장비 목록을 엑셀에서 가져오면 명단을 다시 입력할 필요가 없고, 예약을 접수할 때는 등록된 장비 상태·점검 일정·자격을 함께 확인한다. 담당자는 중복 신청을 사후에 조율하는 대신, 충돌 검사를 마치고 접수된 요청의 승인 여부를 판단한다. ZEUS 예약이 내부 일정에 자동 반영되는 흐름은 이번 시나리오에 포함하지 않는다.

![장비 명단 일괄 등록 화면](images/web-import.png)

*그림: 센터 담당자가 지원 양식의 장비 명단을 일괄 등록하는 화면.*

![웹 장비 조회 화면](images/web-equipment.png)

*그림: 연구원이 등록된 장비를 조회하는 화면. 두 그림은 각 기능의 화면 예시이며 동일 파일의 업로드 전후를 보여주는 것은 아니다.*

### 구현 및 검증 사례

반도체 장비는 생산 공장(FAB)과 대학 공동기기센터 모두에서 여러 사람이 시간 단위로 나눠 쓰고, 같은 장비에 엔지니어의 점검·수리도 수시로 들어간다. 이 시스템은 PostgreSQL에 장비, 사용자, 작업자 장비 사용 자격, 예약, 가동 이력, 유지보수, 장비 상태 변경 이력을 저장하고, Flask 웹 화면과 Python(psycopg) 명령줄 프로그램으로 예약·승인·가동·유지보수 업무를 처리한다.

핵심 문제는 **같은 장비·같은 시간대의 중복 예약**과 **유지보수 중인 장비에 예약이 승인되는 상태 불일치**이다. 이를 위해 모든 쓰기 트랜잭션이 대상 장비 행을 먼저 잠그도록(`SELECT … FOR UPDATE`) 하여 같은 장비에 대한 작업을 한 줄로 세우고, 예약 테이블에는 시간 구간 겹침을 막는 `EXCLUDE` 제약조건을 두어 프로그램 실수가 있어도 DB가 중복을 거부하게 한다.

여러 테이블을 함께 바꾸는 작업(가동 시작·종료, 유지보수 시작·예정 등록·완료)은 하나의 트랜잭션으로 묶어, 중간에 오류나 연결 끊김이 생기면 전부 롤백된다.

또한 장비 종류별 교육을 이수해 자격이 유효한 작업자만 그 종류의 장비를 예약·가동할 수 있도록 작업자–장비 종류 자격(다대다 관계)을 관리한다.

**업무 규칙**

| 번호 | 규칙 | 보장 방법 |
|---|---|---|
| BR-1 | 같은 장비에서 대기·승인 상태 예약끼리는 시간이 겹칠 수 없다 | 장비 행 잠금 + `EXCLUDE USING gist` |
| BR-2 | 예약은 종료 > 시작, 최대 12시간, 시작 시각은 현재 이후 | `CHECK` 2개 + 프로그램 검사(과거 시각) |
| BR-3 | 고장(DOWN) 장비, 예정·진행 중 유지보수와 겹치는 예약은 신청·승인할 수 없다. 차단 구간은 예정 = [planned_start_at, planned_end_at), 진행 중 = [start_at, planned_end_at)이며, 진행 중인데 예정 종료가 지났으면 완료될 때까지 계속 막는다 | 장비 행 잠금 후 상태·유지보수 확인(QRY-09) |
| BR-4 | 장비 한 대에 진행 중인 유지보수는 1건뿐이고, 가동 중(RUNNING)·유지보수 중(MAINTENANCE)인 장비는 유지보수를 시작할 수 없다. 같은 장비의 예정 유지보수끼리는 계획 시간이 겹칠 수 없다 | 부분 `UNIQUE` 인덱스 + 예정 행 `EXCLUDE` + 상태 확인 |
| BR-5 | 유지보수를 시작하거나 예정으로 등록하면 그 시간과 겹치는 대기·승인 예약이 자동 취소되고 원인 유지보수가 기록된다. 가동 기록이 있는 예약은 취소하지 않으며, 겹침이 남으면 등록·시작을 거부한다 | 같은 트랜잭션의 `UPDATE`(QRY-22) + 복합 FK `(cancelled_by_maintenance_id, equipment_id)` + 남은 겹침 확인(QRY-10) |
| BR-6 | 가동은 본인의 승인된 예약으로만, 예약 시간(시작 15분 전 ~ 종료) 안에서, 장비가 IDLE일 때 시작한다. 예약 1건당 가동 기록은 1건 | 프로그램 검사 + `operation_log.reservation_id UNIQUE` |
| BR-7 | 예약 취소는 본인(관리자는 모두)이, 대기·승인 상태이고 가동 전일 때만 가능하며 취소자를 기록한다. 반려(REJECTED)는 관리자가 대기 예약에만 할 수 있다 | 조건부 `UPDATE … WHERE status IN (…)` (QRY-15, QRY-33) |
| BR-8 | 장비 상태가 바뀔 때마다 변경 이력이 같은 트랜잭션에서 기록된다 | 상태 변경과 이력 `INSERT`를 한 트랜잭션으로 |
| BR-9 | 작업자는 해당 장비 종류의 자격이 예약 기간 내내(이어지는 자격 기간은 합쳐서) 유효할 때만 예약할 수 있고, 가동 시작 시점에도 유효해야 한다. 갱신하면 새 행이 추가되어 과거 자격이 이력으로 남고, 같은 사용자·종류의 자격 기간은 겹칠 수 없다 | 복합 PK `(user_id, type_code, certified_at)` + `EXCLUDE`(기간 겹침) + `CHECK` + 예약·가동 트랜잭션 안의 자격 확인(QRY-30) |
| BR-10 | 승인·반려·완료된 예약에는 처리자와 처리 시각이 있어야 하고 대기 예약에는 없다. 취소된 예약에는 취소한 사용자 또는 원인 유지보수 중 정확히 하나가 기록되며, 취소·반려에는 사유가 필수다 | `CHECK` 3개 (`ck_reservation_review`, `ck_reservation_cancel_actor`, `ck_reservation_reason`) |

**v2 설계 변경 요약 (2026-12-16)** — 테이블 8개는 그대로 두고 3개 테이블의 내부 구조만 바꿨다.

| 테이블 | 변경 | 이유 |
|---|---|---|
| **maintenance** | 계획 시각(`planned_start_at`)과 실제 시각(`start_at`·`end_at`)을 분리하고 상태에 `SCHEDULED`·`CANCELLED` 추가 | 예정된 예방점검(PM)을 미리 등록할 수 없었다 |
| **reservation** | 상태 `REJECTED` 추가, `approved_by` → `reviewed_by` + `reviewed_at`, `cancelled_by`, `cancelled_by_maintenance_id`(복합 FK) 추가 | 반려와 취소가 구분되지 않았고, 자동 취소 원인이 문자열로만 남았으며, `APPROVED`인데 승인자가 NULL일 수 있었다 |
| **operator_qualification** | PK를 `(user_id, type_code, certified_at)`로 변경, 기간 겹침 `EXCLUDE` 추가 | 갱신하면 과거 자격 기간이 사라져 과거 예약의 자격 근거를 확인할 수 없었다 |

그 밖에 `--fail-at`의 모르는 단계명을 거부하도록 했고(단계명이 틀리면 오류 주입 없이 COMMIT되던 문제), 질의 파일에 없던 직접 SQL을 QRY-37로 옮겼다.

예약 신청이 접수되면 승인 대기로 기록되며, 실제 이용은 담당자의 승인 이후에 진행된다. 점검과 장비 상태는 센터가 시스템에 기록한 정보를 기준으로 판단한다. 장비를 직접 제어하거나 고장을 자동으로 감지하는 것은 아니다.

## 2. 사용자

| 사용자 | 설명 | 데이터 접근 범위 |
|---|---|---|
| 작업자 (OPERATOR) | 공정 엔지니어·오퍼레이터. 장비를 예약하고 실제로 가동한다 | 장비·예약 현황 조회, **자격이 있는 장비 종류에 한해** 본인 예약 신청·취소, 본인 예약의 가동 시작·종료 기록, 본인 사용 내역 조회 |
| 설비 엔지니어 (ENGINEER) | 장비 점검·수리 담당 | 작업자 권한 중 조회 전체 + 유지보수 즉시 시작·예정 등록·예정 시작·예정 취소·완료, 장비 상태 변경(IDLE↔DOWN), 유지보수·상태 이력 조회 |
| 관리자 (ADMIN) | 생산관리 담당. 예약 승인권자 | 모든 조회 + 장비 등록, 작업자 자격 등록·갱신, 예약 승인·반려, 모든 예약 취소, 기간별 통계 조회 |

> 보고서와 발표자료에서는 같은 역할을 연구원(작업자), 점검 담당자(설비 엔지니어), 운영 담당자(관리자)로 부른다.
로그인은 `app_user.login_id`와 비밀번호로 하며, 비밀번호는 bcrypt 해시(`pgcrypto`의 `crypt()`)로만 저장합니다. 프로그램은 명령마다 역할을 확인해 권한이 없으면 SQL을 실행하지 않습니다.

## 3. 시나리오

> 실행 예시는 최종 시연일(2026-12-18)에 `seed.sql`로 초기화한 DB를 기준으로 합니다. 시드 직후 상태: CVD-02 유지보수 중(~12-24), PVD-02 고장(DOWN), 12-21~22에 예약 5건(#1593~#1597). 새 예약 번호는 #1598부터, 새 유지보수 번호는 #38부터 붙습니다. **각 시나리오는 시드 직후 상태에서 따로 실행한다고 가정합니다.**
> DB 접속 정보(`<서버주소>:<포트>`, 사용자·DB 이름 `<본인 아이디>`)는 `.env`의 PGHOST·PGPORT·PGUSER·PGDATABASE(또는 같은 이름의 환경변수)에서 읽고, DB 비밀번호는 `~/.pgpass`(chmod 600)에서 읽습니다. 로그인 계정은 환경변수 `EQ_USER`, `EQ_PASSWORD`로 넘깁니다.
> SC-02·SC-03·SC-05의 실행 예시는 2026-12-16에 시드 직후 DB에서 실제로 실행한 출력을 옮긴 것입니다(시각은 실행 시점 값). SC-01·SC-04·SC-06은 흐름을 설명하는 예시이며, 실제 실행 결과는 4.7절에 기록했습니다.

### SC-01. 작업자의 장비 예약부터 가동 완료까지 (정상)

- **사용자**: 작업자 김작업(op_kim), 관리자(admin)
- **상황**: 12월 21일 오전에 식각 공정 Lot을 진행해야 해서 비어 있는 Etcher를 찾아 예약하려 한다.
- **목표**: 사용 가능한 장비를 찾아 예약하고, 승인받은 뒤 실제 가동 시작·종료를 기록한다.

**진행 흐름**

1. 작업자가 기간과 장비 종류를 주어 사용 가능한 장비를 조회한다. → 프로그램은 `equipment`, `equipment_type`을 조인하고, 그 시간에 겹치는 `reservation`(대기·승인)과 예정·진행 중 `maintenance`가 **없는** 장비만 고른다 (QRY-04, NOT EXISTS 서브쿼리). DOWN 장비는 제외된다.
2. 작업자가 ETCH-02를 10:00~14:00로 예약 신청한다. → 트랜잭션 안에서 `equipment` 행을 잠그고(QRY-06) `operator_qualification`에서 김작업의 ETCH 자격이 예약 기간에 유효한지(QRY-30), 유지보수 겹침(QRY-09)·예약 겹침(QRY-10)을 확인한 뒤 `reservation`에 PENDING 행을 추가한다(QRY-11).
3. 관리자가 승인 대기 목록을 보고 예약을 승인한다. → 장비 행 잠금(QRY-12) → 예약 행 확인(QRY-13) → `status='PENDING'`일 때만 APPROVED로 바꾼다(QRY-14).
4. 예약 당일, 작업자가 가동을 시작한다. → 한 트랜잭션에서 장비 잠금, 예약 검증(본인·승인·시간 창·자격 유효(QRY-30)), `operation_log` INSERT(QRY-17), `equipment.status` IDLE→RUNNING(QRY-07), 상태 이력 INSERT(QRY-08).
5. 작업이 끝나면 처리한 웨이퍼 수와 함께 종료를 기록한다. → 한 트랜잭션에서 `operation_log` 종료 시각·결과(QRY-18), `reservation` COMPLETED(QRY-19), 장비 RUNNING→IDLE(QRY-07), 이력(QRY-08).
6. 작업자가 본인 사용 내역을 조회한다 (QRY-20, 4개 테이블 JOIN).

**실행 예시**

```bash
$ # DB 접속 정보는 .env(PGHOST·PGPORT·PGUSER·PGDATABASE)에 한 번 설정, 비밀번호는 ~/.pgpass (이 단계에서 따로 설정할 것은 없다)
$ export EQ_USER=op_kim EQ_PASSWORD=pass1234

$ python src/app.py equip available --from "2026-12-21 10:00" --to "2026-12-21 14:00" --type ETCH
CODE     TYPE    NAME           LOCATION   STATUS
ETCH-02  Etcher  Dry Etcher #2  FAB1-BAY1  IDLE
ETCH-03  Etcher  Dry Etcher #3  FAB1-BAY2  IDLE
(2건 — ETCH-01은 09:00~13:00 예약과 겹쳐 제외)

$ python src/app.py reserve create ETCH-02 --from "2026-12-21 10:00" --to "2026-12-21 14:00" --purpose "Lot A2612 게이트 식각"
[OK] 예약 #1598 신청 완료 (ETCH-02, 2026-12-21 10:00~14:00, 상태: PENDING — 관리자 승인 대기)

$ EQ_USER=admin python src/app.py reserve approve 1598
[OK] 예약 #1598 승인 (ETCH-02, op_kim, 2026-12-21 10:00~14:00)

# --- 2026-12-21 09:55 ---
$ python src/app.py op start 1598
[OK] 가동 시작: 예약 #1598 / ETCH-02 상태 IDLE → RUNNING (가동 기록 #1433)

# --- 2026-12-21 13:40 ---
$ python src/app.py op end 1598 --wafers 25
[OK] 가동 종료: ETCH-02 RUNNING → IDLE, 3.75시간, 웨이퍼 25매, 예약 #1598 COMPLETED

$ python src/app.py op history --mine --limit 3
ID    EQUIP    START             END               HOURS  WAFERS  RESULT
1433  ETCH-02  2026-12-21 09:55  2026-12-21 13:40  3.75   25      NORMAL
…
```

> 시연에서는 가동 시작 시각이 예약 시간 안에 있어야 하므로, 시연 직전에 "현재 시각 + 5분"으로 예약을 만들어 같은 흐름을 보여 줍니다.

**결과**: `reservation`에 #1598 1행 추가(PENDING → APPROVED → COMPLETED, `reviewed_by`=admin), `operation_log`에 1행 추가(ended_at, wafer_count=25, result=NORMAL), `equipment` ETCH-02의 status는 최종 IDLE, `equipment_status_history`에 IDLE→RUNNING, RUNNING→IDLE 2행 추가.

### SC-02. 두 작업자가 같은 장비·같은 시간대를 동시에 예약 (예외 — 동시 갱신)

- **사용자**: 작업자 김작업(op_kim), 한라인(op_han)
- **상황**: 두 작업자가 터미널 두 개에서 ETCH-03의 12-22 09:00~12:00를 거의 동시에 예약한다. 두 트랜잭션 모두 "겹치는 예약 없음"을 확인한 뒤 INSERT하면 중복 예약이 생긴다(갱신 손실과 같은 경쟁 상태).
- **기대 동작**: 정확히 1건만 성공하고, 다른 1건은 "이미 예약된 시간대" 오류와 함께 ROLLBACK된다.

**진행 흐름**

1. 작업자 A의 트랜잭션이 ETCH-03 행을 `FOR UPDATE`로 잠근다 (QRY-06).
2. 작업자 B의 트랜잭션도 같은 행을 잠그려다 **대기**한다.
3. A가 겹침 확인(QRY-10, 0행) 후 예약을 INSERT하고(QRY-11) COMMIT한다.
4. B가 잠금을 얻고 겹침을 확인한다. READ COMMITTED에서는 문장마다 새 스냅샷을 쓰므로 A가 방금 커밋한 예약이 보인다 → 프로그램이 ROLLBACK하고 오류를 출력한다.
5. (2중 방어) 프로그램이 잠금을 빠뜨린 경우에도 `ex_reservation_no_overlap` EXCLUDE 제약조건 때문에 두 번째 INSERT는 SQLSTATE `23P01`로 실패하고, 프로그램은 이를 같은 오류 메시지로 바꿔 보여 준다.

**실행 예시** (`--hold 5`: 시연용 옵션. 잠금을 얻은 뒤 커밋 전에 5초 멈춰 경쟁 상황을 재현한다)

```bash
# 터미널 1
$ EQ_USER=op_kim python src/app.py reserve create ETCH-03 --from "2026-12-22 09:00" --to "2026-12-22 12:00" --purpose "동시성 테스트" --hold 5
[HOLD] 5초 대기 중 (잠금 유지)…
[OK] 예약 신청: #1598 ETCH-03 2026-12-22 09:00 ~ 2026-12-22 12:00 (PENDING)

# 터미널 2 (터미널 1 실행 1초 뒤)
$ EQ_USER=op_han python src/app.py reserve create ETCH-03 --from "2026-12-22 10:00" --to "2026-12-22 11:00" --purpose "동시성 테스트"
(약 4초 대기)
[ERROR] 예약 #1598(2026-12-22 09:00 ~ 2026-12-22 12:00, PENDING)와 시간이 겹칩니다 변경 사항 없음(ROLLBACK)

# 확인
$ psql -h <서버주소> -p <포트> -U <본인 아이디> -d <본인 아이디> -c "SELECT reservation_id, user_id, start_at, end_at, status FROM reservation WHERE equipment_id = 3 AND start_at >= '2026-12-22'"
```

**결과**: ETCH-03의 해당 시간대 예약은 1건(#1598)만 존재한다. 실패한 트랜잭션의 INSERT는 남지 않는다. 테스트 스크립트 `tests/concurrent_reserve.sh`는 같은 요청 10개를 동시에 보내 성공 1건, 실패 9건, DB 예약 1건을 확인한다.

### SC-03. 긴급 수리(REPAIR)와 예약 승인이 동시에 발생, 예정 예방점검(PM) (예외 — 동시 갱신)

- **사용자**: 설비 엔지니어 박정비(eng_park), 관리자(admin)
- **상황**: ETCH-01에 RF 알람이 떠 엔지니어가 **긴급 수리(REPAIR)** 를 바로 시작하는 순간, 관리자가 같은 장비의 대기 예약 #1595(12-21 14:00~17:00)를 승인한다. 순서가 꼬이면 "유지보수 중인데 승인된 예약"이 남는다. 별도로, 정기 **예방점검(PM)** 은 미리 날짜를 정해 예정으로 등록해 두고 그날 시작한다.
- **기대 동작**: 두 작업은 장비 행 잠금으로 직렬화된다. 수리가 먼저 커밋되면 겹치는 예약(#1593 승인, #1595 대기)은 자동 취소되어 원인 유지보수가 기록되고 승인 요청은 실패한다. 승인이 먼저 커밋되어도 곧이어 유지보수 트랜잭션이 그 예약을 취소하므로, 어느 순서든 **유지보수 시간과 겹치는 대기·승인 예약은 0건**이다.

| 구분 | 명령 | 장비 상태 | 예약 자동 취소 시점 |
|---|---|---|---|
| 긴급 수리·즉시 점검 (REPAIR 등) | `maint start` | 즉시 IDLE→MAINTENANCE | 시작할 때 |
| 정기 예방점검 (PM) 예정 | `maint schedule` → (당일) `maint begin` | 예정 등록 때는 변하지 않음, `begin`에서 MAINTENANCE | 예정 등록할 때, `begin`할 때 |

**진행 흐름 — 긴급 수리**

1. 엔지니어의 트랜잭션이 ETCH-01 행을 잠근다 (QRY-06). 장비가 RUNNING·MAINTENANCE이면 거부한다.
2. 관리자의 승인 트랜잭션은 예약을 통해 같은 장비 행을 잠그려다(QRY-12) 대기한다.
3. 엔지니어 트랜잭션: `maintenance` INSERT(QRY-21, 상태 IN_PROGRESS) → 겹치는 예약 CANCELLED + `cancelled_by_maintenance_id` 기록, 가동 기록이 있는 예약은 제외(QRY-22) → 남은 겹침 확인(QRY-10) → 장비 IDLE→MAINTENANCE(QRY-07) → 이력(QRY-08) → COMMIT.
4. 관리자 트랜잭션이 잠금을 얻고 예약을 다시 읽으면(QRY-13) CANCELLED → ROLLBACK, 오류 출력.
5. 두 트랜잭션 모두 "장비 행 → 예약 행" 순서로 잠그므로 교착 상태가 생기지 않는다. 그래도 `40P01`·`55P03`이 나면 프로그램이 ROLLBACK 후 최대 3번 재시도한다.

**실행 예시 — 긴급 수리** (시연일 12-18 15:00에는 `--hours 72`로 같은 예약 2건이 취소된다. 아래는 12-16 23:46에 실행해 12-21 예약까지 덮도록 `--hours 115`를 준 실제 출력이다)

```bash
# 터미널 1
$ EQ_USER=eng_park python src/app.py maint start ETCH-01 --type REPAIR --hours 115 --desc "RF 매칭 유닛 교체" --hold 5
[HOLD] 5초 대기 중 (잠금 유지)…
[OK] 유지보수 시작: #38 ETCH-01 IDLE → MAINTENANCE (2026-12-16 23:46 ~ 2026-12-21 18:46 예정)
     겹친 예약 2건 자동 취소: #1593, #1595

# 터미널 2 (1초 뒤)
$ EQ_USER=admin python src/app.py reserve approve 1595
(약 4초 대기)
[ERROR] 예약 #1595는 CANCELLED 상태 — PENDING만 승인할 수 있습니다 변경 사항 없음(ROLLBACK)

$ EQ_USER=eng_park python src/app.py maint done 38
[OK] 유지보수 완료: #38 (2026-12-16 23:46 ~ 2026-12-16 23:46) 장비 IDLE
```

**결과**: `maintenance`에 #38 1행(REPAIR), 예약 #1593·#1595는 CANCELLED + `cancelled_by_maintenance_id = 38` + `cancel_reason`, `equipment_status_history`에 IDLE→MAINTENANCE 1행(완료 후 MAINTENANCE→IDLE). 승인 트랜잭션은 아무것도 바꾸지 않는다.

**진행 흐름·실행 예시 — 정기 예방점검(PM) 예정**

1. 엔지니어가 2주 뒤 PM을 예정으로 등록한다. 장비 행을 잠그고 겹침을 확인한 뒤(QRY-09) `SCHEDULED` 행을 만든다(QRY-34). 겹치는 대기·승인 예약은 이때 취소되고(QRY-22), 장비 상태는 바뀌지 않는다.
2. 예정 구간에는 새 예약을 신청할 수 없고, 사용 가능 장비 조회에서도 빠진다(QRY-09, QRY-04).
3. 당일 `maint begin`으로 시작하면 `IN_PROGRESS`가 되고 장비가 MAINTENANCE로 바뀐다(QRY-35, 07, 08). RUNNING 장비에서는 시작할 수 없다.

```bash
$ EQ_USER=eng_park python src/app.py maint schedule ETCH-02 --type PM --from "2026-12-28 08:00" --hours 6 --desc "정기 예방점검"
[OK] 유지보수 예정 등록: #39 ETCH-02 2026-12-28 08:00 ~ 2026-12-28 14:00 (SCHEDULED, 장비 상태 변경 없음)

$ EQ_USER=op_kim python src/app.py reserve create ETCH-02 --from "2026-12-28 10:00" --to "2026-12-28 11:00" --purpose x
[ERROR] 유지보수 #39(종료 예정 2026-12-28 14:00)와 시간이 겹칩니다 변경 사항 없음(ROLLBACK)

$ EQ_USER=eng_park python src/app.py maint begin 39
[OK] 예정 유지보수 시작: #39 IDLE → MAINTENANCE (2026-12-16 23:46 ~ 2026-12-28 14:00 예정)
```

(마지막 `begin`은 설명을 위해 예정일 전에 실행한 출력이다. `maint begin`은 예정 시각과 무관하게 호출한 시각에 시작하며, 그 시각부터 계획 종료까지 겹치는 예약을 다시 취소한다.)

### SC-04. 유지보수 등록 도중 프로그램 중단 (예외 — 트랜잭션 도중 중단)

- **사용자**: 설비 엔지니어 박정비(eng_park)
- **상황**: ETCH-01 유지보수를 등록하는 트랜잭션이 `maintenance` INSERT, 겹치는 예약 2건 자동 취소, 장비 상태 변경까지 실행한 뒤, 커밋 직전에 사용자가 Ctrl+C를 누르거나 네트워크가 끊긴다.
- **기대 동작**: 일부만 반영된 데이터(유지보수 행은 있는데 장비는 IDLE, 예약만 취소됨 등)가 남지 않고 전체가 ROLLBACK된다.

**진행 흐름**

1. 엔지니어가 `--hold 10` 옵션으로 유지보수 등록을 실행한다. 프로그램은 QRY-06, 21, 22, 10, 07, 08을 실행한 뒤 COMMIT 전에 10초 대기한다.
2. 대기 중 Ctrl+C를 누른다. 프로그램은 `KeyboardInterrupt`를 잡아 `conn.rollback()`을 호출하고 연결을 닫는다.
3. 프로그램이 강제 종료(`kill -9`)되어 ROLLBACK을 보내지 못해도, PostgreSQL은 연결이 끊긴 세션의 열린 트랜잭션을 커밋하지 않고 버린다(원자성).
4. 다른 터미널에서 `maintenance`, `reservation`, `equipment`, `equipment_status_history`를 조회해 변화가 없음을 확인한다. 대기 중에는 다른 세션에서 이 변경들이 보이지 않는 것(커밋 전 데이터 비공개)도 함께 확인한다.

**실행 예시**

```bash
$ EQ_USER=eng_park python src/app.py maint start ETCH-01 --type REPAIR --hours 115 --desc "중단 테스트" --hold 10
[HOLD] 10초 대기 중 (잠금 유지)…
^C
[ABORT] 사용자 중단 — ROLLBACK 완료, 변경 사항 없음

$ psql -h <서버주소> -p <포트> -U <본인 아이디> -d <본인 아이디> \
    -c "SELECT status FROM equipment WHERE equipment_code = 'ETCH-01'" \
    -c "SELECT count(*) FROM maintenance WHERE equipment_id = 1 AND status = 'IN_PROGRESS'" \
    -c "SELECT reservation_id, status FROM reservation WHERE reservation_id IN (1593, 1595)"
 status
--------
 IDLE
 count
-------
     0
 reservation_id |  status
----------------+----------
           1593 | APPROVED
           1595 | PENDING
```

**결과**: 네 테이블 모두 실행 전과 같다(예약 #1593 APPROVED, #1595 PENDING 유지, 상태 이력 추가 없음). 시퀀스 번호(#38)만 소비되는데, 이는 PostgreSQL 시퀀스의 정상 동작이며 데이터 일관성에는 영향이 없다.

### SC-05. 잘못된 입력 (예외 — 제약조건 위반)

- **사용자**: 작업자 이공정(op_lee)
- **상황**: 종료 시각이 시작보다 빠른 예약, 12시간을 넘는 예약, 없는 장비 코드, 고장 장비·유지보수 중 장비 예약을 시도한다. 자격이 없거나 만료된 작업자가 예약을 시도한다. 또 장비 검색어에 SQL 문자열을 넣어 본다.
- **기대 동작**: 프로그램이 먼저 검사해 친절한 메시지를 내고, 프로그램 검사를 우회하더라도 DB 제약조건(CHECK, FK, EXCLUDE)이 거부한다. 모든 질의는 매개변수화되어 SQL 인젝션이 통하지 않는다.

**실행 예시**

```bash
$ EQ_USER=op_lee python src/app.py reserve create CVD-01 --from "2026-12-23 15:00" --to "2026-12-23 12:00" --purpose test
[ERROR] 종료 시각은 시작 시각보다 늦어야 합니다 변경 사항 없음(ROLLBACK)

$ EQ_USER=op_lee python src/app.py reserve create CVD-01 --from "2026-12-23 00:00" --to "2026-12-23 13:00" --purpose test
[ERROR] 예약은 최대 12시간까지입니다 변경 사항 없음(ROLLBACK)

$ EQ_USER=op_lee python src/app.py reserve create CVD-99 --from "2026-12-23 09:00" --to "2026-12-23 11:00" --purpose test
[ERROR] 없는 장비: CVD-99 변경 사항 없음(ROLLBACK)

$ EQ_USER=op_lee python src/app.py reserve create PVD-02 --from "2026-12-23 09:00" --to "2026-12-23 11:00" --purpose test
[ERROR] PVD-02는 DOWN 상태라 예약할 수 없습니다 변경 사항 없음(ROLLBACK)

$ EQ_USER=op_lee python src/app.py reserve create CVD-02 --from "2026-12-23 09:00" --to "2026-12-23 11:00" --purpose test
[ERROR] 유지보수 #37(종료 예정 2026-12-24 18:00)와 시간이 겹칩니다 변경 사항 없음(ROLLBACK)

$ EQ_USER=op_jung python src/app.py reserve create PVD-01 --from "2026-12-23 09:00" --to "2026-12-23 11:00" --purpose test
[ERROR] PVD 장비 사용 자격이 예약 기간(2026-12-23~2026-12-23) 내내 유효하지 않습니다 변경 사항 없음(ROLLBACK)

$ EQ_USER=op_cho python src/app.py reserve create LITHO-02 --from "2026-12-23 09:00" --to "2026-12-23 11:00" --purpose test
[ERROR] LITHO 장비 사용 자격이 예약 기간(2026-12-23~2026-12-23) 내내 유효하지 않습니다 변경 사항 없음(ROLLBACK)

$ EQ_USER=op_lee python src/app.py equip list --keyword "x' OR '1'='1"
코드  종류  이름  위치  상태  다음 예약
----  ----  ----  ----  ----  ---------
총 0건 — 1/1 페이지


# 관리자가 자격을 갱신하면(새 행 추가, QRY-31) 같은 예약이 성공한다. 만료된 옛 행은 이력으로 남는다
$ EQ_USER=admin python src/app.py qual grant op_cho LITHO --from 2026-12-18 --to 2028-12-17
[OK] 자격 등록: op_cho / LITHO / 2026-12-18 ~ 2028-12-17
$ EQ_USER=op_cho python src/app.py reserve create LITHO-02 --from "2026-12-23 09:00" --to "2026-12-23 11:00" --purpose test
[OK] 예약 신청: #1598 LITHO-02 2026-12-23 09:00 ~ 2026-12-23 11:00 (PENDING)
$ EQ_USER=admin python src/app.py qual list --user op_cho
로그인  이름    부서        장비 종류            취득일      만료일      남은 일수  상태
------  ------  ----------  -------------------  ----------  ----------  ---------  -------
op_cho  조수율  포토공정팀  Lithography Scanner  2024-12-01  2026-11-30  -16        EXPIRED
op_cho  조수율  포토공정팀  Lithography Scanner  2026-12-18  2028-12-17  732        FUTURE
2건

# 만료 전에 겹치는 기간으로 갱신하려 하면 거부, 같은 취득일이면 정정
$ EQ_USER=admin python src/app.py qual grant op_cho LITHO --from 2026-06-01 --to 2027-06-01
[ERROR] op_cho의 LITHO 자격 기간이 기존 자격과 겹칩니다 — 갱신은 기존 만료일 다음 날 이후를 취득일로 등록하세요 (같은 취득일이면 정정). 충돌: conflicting key value violates exclusion constraint "ex_qualification_no_overlap" 변경 사항 없음(ROLLBACK)
$ EQ_USER=admin python src/app.py qual grant op_cho LITHO --from 2026-12-18 --to 2028-12-31
[OK] 자격 등록: op_cho / LITHO / 2026-12-18 ~ 2028-12-31
```

**결과**: 오류가 난 요청은 어떤 테이블에도 행을 추가·변경하지 않는다. (자격 갱신 후 예약만 `operator_qualification` 1행 추가 — 만료된 옛 자격 행은 이력으로 보존 — 와 `reservation` 1행 추가)

### SC-06. 관리자의 기간별 장비 사용 통계 조회 (정상)

- **사용자**: 관리자(admin)
- **상황**: 월말 회의에서 장비별 가동률과 장비 종류별 월간 사용량을 보고해야 한다.
- **목표**: 기간을 지정해 장비별 가동 횟수·웨이퍼 수·가동 시간·유지보수 시간·가동률과, 월별·종류별 집계를 본다.

**진행 흐름**

1. 관리자가 기간을 지정해 장비별 통계를 요청한다. → CTE로 기간 안의 가동 시간(`operation_log`+`reservation`)과 유지보수 시간(`maintenance`)을 장비별로 따로 집계한 뒤 `equipment`에 LEFT JOIN한다 (QRY-27). 기간 경계에 걸친 가동은 겹치는 부분만 계산한다.
2. 월별·장비 종류별 집계를 요청한다 (QRY-28, GROUP BY + FILTER).

**실행 예시**

```bash
$ EQ_USER=admin python src/app.py stats usage --from 2026-11-01 --to 2026-11-23
CODE      TYPE                 RUNS  WAFERS  RUN_H  MAINT_H  UTIL%
PVD-01    PVD (Sputter)          40     727  112.1      0.0   21.2
CVD-03    CVD                    34     609   97.7      0.0   18.5
ETCH-01   Etcher                 35     564   95.4      0.0   18.1
…
LITHO-02  Lithography Scanner    22     402   54.6      0.0   10.3

$ EQ_USER=admin python src/app.py stats monthly --from 2026-09-01 --to 2026-12-01
MONTH    TYPE                 RUNS  WAFERS  RUN_H  ABORTED
2026-09  CMP                    85    1662  224.4        3
2026-09  CVD                   119    2173  336.0        3
…
```

**결과**: 조회만 하므로 데이터베이스 변경 없음.

## 4. 시스템 구조

### 4.1 구성 요소

```
[작업자 / 엔지니어 / 관리자]
   │ 명령줄 (python src/app.py <그룹> <동작> …)     │ 웹 브라우저 (python src/web.py)
   ▼                                               ▼
[응용 프로그램 — Python 3.12 + psycopg 3, 웹은 Flask 3.1]
   ├─ app.py          명령줄 진입점
   ├─ web.py          Flask 웹 화면 (src/templates/, src/static/ 사용, waitress로 실행)
   ├─ services.py     웹과 명령줄이 공유하는 업무 로직   ← [확인] 실제 역할에 맞게 문구 조정
   ├─ auth.py, equipment.py, qualification.py, reservation.py,
   │  operation.py, maintenance.py, report.py             ← [확인] 실제 파일 목록과 대조
   └─ db.py           연결, run_transaction(): BEGIN/COMMIT/ROLLBACK, 재시도
        │  SQL (매개변수화, %s 자리표시자)
        ▼
[PostgreSQL 16 — <서버주소>:<포트>, DB 이름 = <본인 아이디>]
        ▲
        └─ DBeaver: 스키마 작성, 데이터 확인, ERD 확인, EXPLAIN 확인
   ※ 오류·중단 시 ROLLBACK, 사용자에게 오류 메시지 출력
```

| 구성 요소 | 역할 | 사용 기술 |
|---|---|---|
| 응용 프로그램 `app.py` | 명령 해석, 권한 확인, 업무 규칙 검사, 트랜잭션 경계 관리 | Python 3.12, argparse |
| 웹 화면 `web.py` | 로그인·권한 확인(CSRF 포함), 장비·예약·가동·유지보수·자격·통계 화면과 엑셀 일괄 등록. 명령줄과 같은 업무 로직 사용 | Flask 3.1.3, waitress(스레드 4개), 요청마다 DB 연결 1개 |
| DB 접근 계층 `db.py` | 연결 생성(접속 정보는 `.env`·PG* 환경변수: `<서버주소>:<포트>`, 사용자·DB 이름 `<본인 아이디>`, 비밀번호는 `~/.pgpass`), 질의 로더(`queries.sql` → `Q["QRY-xx"]`), 트랜잭션 실행·롤백·재시도 | psycopg 3.3 (`psycopg[binary]`) |
| DBMS | 데이터 저장, 제약조건·잠금으로 무결성·동시성 보장 | PostgreSQL 16, 확장 `btree_gist`, `pgcrypto` |
| 개발 도구 | 스키마 작성·조회, 실행 계획 확인 | DBeaver |
| 테스트 스크립트 | 동시 요청·롤백·제약 검증 (`tests/`) | bash + psql, Python `subprocess`·`threading` |

### 4.2 테이블 구성

ERD(semidb/docs/SemiDB_erd.pdf)의 테이블 8개입니다. 컬럼별 상세는 4.2.1 데이터 사전, 정규화 근거는 4.2.2에 있습니다.

| 테이블 | 설명 | 기본키 | 외래키 | 주요 제약조건 (UNIQUE, CHECK, NOT NULL) |
|---|---|---|---|---|
| `app_user` | 사용자(작업자·엔지니어·관리자) | `user_id` | — | `UNIQUE(login_id)`, `CHECK (role IN ('OPERATOR','ENGINEER','ADMIN'))`, password_hash·name NOT NULL |
| `equipment_type` | 장비 종류(ETCH, CVD, PVD, CMP, LITHO) | `type_code` | — | `UNIQUE(type_name)` |
| `equipment` | 장비 한 대와 현재 상태 | `equipment_id` | `type_code → equipment_type` | `UNIQUE(equipment_code)`, `CHECK (status IN ('IDLE','RUNNING','MAINTENANCE','DOWN'))` |
| `operator_qualification` | 작업자의 장비 종류별 사용 자격과 갱신 이력 (`app_user`–`equipment_type` 다대다 연결) | (`user_id`, `type_code`, `certified_at`) 복합키 | `user_id → app_user`, `type_code → equipment_type`, `certified_by → app_user` | `CHECK (expires_at > certified_at)`, **`EXCLUDE USING gist (user_id WITH =, type_code WITH =, daterange(certified_at, expires_at, '[]') WITH &&)`**, 모든 컬럼 NOT NULL |
| `reservation` | 장비 예약 | `reservation_id` | `equipment_id → equipment`, `user_id → app_user`, `reviewed_by → app_user`·`cancelled_by → app_user`(NULL 허용), **`(cancelled_by_maintenance_id, equipment_id) → maintenance(maintenance_id, equipment_id)`**(복합 FK, NULL 허용) | `CHECK (end_at > start_at)`, `CHECK (end_at - start_at <= '12 hours')`, `CHECK (status IN ('PENDING','APPROVED','REJECTED','CANCELLED','COMPLETED'))`, `ck_reservation_reason`·`ck_reservation_review`·`ck_reservation_cancel_actor`, **`EXCLUDE USING gist (equipment_id WITH =, tstzrange(start_at,end_at) WITH &&) WHERE status IN ('PENDING','APPROVED')`** |
| `operation_log` | 예약에 따른 실제 가동 기록 | `operation_id` | `reservation_id → reservation` | `UNIQUE(reservation_id)`(예약 1건당 1회), `CHECK (ended_at > started_at)`, `CHECK (wafer_count >= 0)`, 종료 시각과 결과는 함께 입력 |
| `maintenance` | 점검·수리 기록 (예정·진행·완료·취소) | `maintenance_id` | `equipment_id → equipment`, `engineer_id → app_user` | `UNIQUE(maintenance_id, equipment_id)`(복합 FK 대상), `CHECK (maint_type IN ('PM','REPAIR','INSPECTION'))`, `CHECK (status IN ('SCHEDULED','IN_PROGRESS','DONE','CANCELLED'))`, `CHECK (planned_end_at > planned_start_at)`, 상태와 실제 시각 CHECK 2개, 장비별 IN_PROGRESS 1건(부분 UNIQUE 인덱스), **예정(SCHEDULED)끼리 계획 구간 겹침 금지 `EXCLUDE`** |
| `equipment_status_history` | 장비 상태 변경 이력 | `history_id` | `equipment_id → equipment`, `changed_by → app_user` | `CHECK (old_status <> new_status)`, 상태값 CHECK |

- 데이터 규모: 시드 기준 사용자 12, 장비 12, 작업자 자격 12, 예약 1,597, 가동 이력 1,432, 유지보수 37, 상태 이력 2,938행 (이력 테이블 1,000행 이상). 인덱스 성능 비교용으로는 별도 대용량 시드(예약·가동 이력 각 10만 행 수준)를 만들어 쓴다 (4.4 참고).

#### 4.2.1 데이터 사전

> 키: PK 기본키, FK 외래키(→ 참조 테이블), UK UNIQUE. CHECK·EXCLUDE 제약은 위 표와 ERD에 표시. 모든 시각은 `TIMESTAMPTZ`(시간대 포함)로 저장하고 DB 시간대는 `Asia/Seoul`.

**app_user** (사용자)

| 컬럼 | 의미 | 자료형 | 키 | NULL | 기본값 |
|---|---|---|---|---|---|
| `user_id` | 사용자 일련번호 | SERIAL | PK | 불가 | 자동 증가 |
| `login_id` | 로그인 아이디 | VARCHAR(30) | UK | 불가 |  |
| `password_hash` | bcrypt 비밀번호 해시 (평문 저장 안 함) | TEXT |  | 불가 |  |
| `name` | 이름 | VARCHAR(50) |  | 불가 |  |
| `role` | 역할: OPERATOR(작업자) / ENGINEER(설비 엔지니어) / ADMIN(관리자) | VARCHAR(10) |  | 불가 |  |
| `department` | 소속 부서 | VARCHAR(50) |  | 허용 |  |
| `is_active` | 계정 사용 여부 (퇴사 시 FALSE, 행은 이력 보존 위해 삭제하지 않음) | BOOLEAN |  | 불가 | `true` |
| `created_at` | 계정 생성 시각 | TIMESTAMPTZ |  | 불가 | `now()` |

**equipment_type** (장비 종류)

| 컬럼 | 의미 | 자료형 | 키 | NULL | 기본값 |
|---|---|---|---|---|---|
| `type_code` | 종류 코드 (ETCH, CVD, PVD, CMP, LITHO) | VARCHAR(10) | PK | 불가 |  |
| `type_name` | 종류 이름 | VARCHAR(50) | UK | 불가 |  |
| `description` | 설명 | TEXT |  | 허용 |  |

**equipment** (장비)

| 컬럼 | 의미 | 자료형 | 키 | NULL | 기본값 |
|---|---|---|---|---|---|
| `equipment_id` | 장비 일련번호 | SERIAL | PK | 불가 | 자동 증가 |
| `equipment_code` | 장비 코드 (예: ETCH-01) | VARCHAR(20) | UK | 불가 |  |
| `type_code` | 장비 종류 | VARCHAR(10) | FK → equipment_type | 불가 |  |
| `name` | 장비 이름 | VARCHAR(100) |  | 불가 |  |
| `location` | 설치 위치 (FAB-BAY) | VARCHAR(30) |  | 불가 |  |
| `status` | 현재 상태: IDLE(대기) / RUNNING(가동) / MAINTENANCE(점검·수리) / DOWN(고장) | VARCHAR(12) |  | 불가 | `'IDLE'` |
| `installed_at` | 설치일 | DATE |  | 불가 |  |
| `updated_at` | 상태 마지막 변경 시각 | TIMESTAMPTZ |  | 불가 | `now()` |

**operator_qualification** (작업자 장비 사용 자격 — 갱신할 때마다 새 행)

| 컬럼 | 의미 | 자료형 | 키 | NULL | 기본값 |
|---|---|---|---|---|---|
| `user_id` | 자격 보유 사용자 | INT | PK, FK → app_user | 불가 |  |
| `type_code` | 자격 대상 장비 종류 | VARCHAR(10) | PK, FK → equipment_type | 불가 |  |
| `certified_at` | 자격 취득·갱신일 (이 자격 기간의 시작) | DATE | PK | 불가 |  |
| `expires_at` | 자격 만료일 (이 날까지 유효) | DATE |  | 불가 |  |
| `certified_by` | 자격을 등록한 관리자 | INT | FK → app_user | 불가 |  |

**reservation** (예약)

| 컬럼 | 의미 | 자료형 | 키 | NULL | 기본값 |
|---|---|---|---|---|---|
| `reservation_id` | 예약 번호 | SERIAL | PK | 불가 | 자동 증가 |
| `equipment_id` | 예약 장비 | INT | FK → equipment | 불가 |  |
| `user_id` | 예약 신청자 | INT | FK → app_user | 불가 |  |
| `start_at` | 사용 시작 시각 | TIMESTAMPTZ |  | 불가 |  |
| `end_at` | 사용 종료 시각 (이 시각은 포함하지 않음) | TIMESTAMPTZ |  | 불가 |  |
| `purpose` | 사용 목적 | VARCHAR(200) |  | 불가 |  |
| `status` | 상태: PENDING(대기) / APPROVED(승인) / REJECTED(반려) / CANCELLED(취소) / COMPLETED(완료) | VARCHAR(10) |  | 불가 | `'PENDING'` |
| `reviewed_by` | 승인·반려한 관리자 (대기 상태에서는 NULL) | INT | FK → app_user | 허용 |  |
| `reviewed_at` | 승인·반려 시각 | TIMESTAMPTZ |  | 허용 |  |
| `cancelled_by` | 취소한 사용자(본인 또는 관리자). 유지보수로 자동 취소되면 NULL | INT | FK → app_user | 허용 |  |
| `cancelled_by_maintenance_id` | 자동 취소의 원인 유지보수 (같은 장비의 유지보수만 가능) | INT | 복합 FK → maintenance(maintenance_id, equipment_id) | 허용 |  |
| `cancel_reason` | 반려·취소 사유 (REJECTED·CANCELLED일 때 필수) | VARCHAR(200) |  | 허용 |  |
| `created_at` | 신청 시각 | TIMESTAMPTZ |  | 불가 | `now()` |
| `updated_at` | 마지막 상태 변경 시각 | TIMESTAMPTZ |  | 불가 | `now()` |

**operation_log** (가동 이력)

| 컬럼 | 의미 | 자료형 | 키 | NULL | 기본값 |
|---|---|---|---|---|---|
| `operation_id` | 가동 기록 번호 | SERIAL | PK | 불가 | 자동 증가 |
| `reservation_id` | 근거 예약 (예약 1건당 1회) | INT | FK → reservation, UK | 불가 |  |
| `started_at` | 가동 시작 시각 | TIMESTAMPTZ |  | 불가 | `now()` |
| `ended_at` | 가동 종료 시각 (NULL = 가동 중) | TIMESTAMPTZ |  | 허용 |  |
| `wafer_count` | 처리 웨이퍼 수 (종료 시 입력) | INT |  | 허용 |  |
| `result` | 결과: NORMAL(정상) / ABORTED(중단) | VARCHAR(10) |  | 허용 |  |
| `note` | 메모 (중단 사유 등) | VARCHAR(200) |  | 허용 |  |

**maintenance** (유지보수 — 계획 구간과 실제 시각을 분리)

| 컬럼 | 의미 | 자료형 | 키 | NULL | 기본값 |
|---|---|---|---|---|---|
| `maintenance_id` | 유지보수 번호 | SERIAL | PK, UK(`maintenance_id`, `equipment_id`) | 불가 | 자동 증가 |
| `equipment_id` | 대상 장비 | INT | FK → equipment | 불가 |  |
| `engineer_id` | 담당 엔지니어 | INT | FK → app_user | 불가 |  |
| `maint_type` | 유형: PM(예방점검) / REPAIR(수리) / INSPECTION(검사) | VARCHAR(12) |  | 불가 |  |
| `description` | 작업 내용 | VARCHAR(300) |  | 불가 |  |
| `planned_start_at` | 계획 시작 시각 (즉시 시작이면 등록 시각) | TIMESTAMPTZ |  | 불가 |  |
| `planned_end_at` | 계획 종료 시각 (이 구간과 겹치는 예약 제한) | TIMESTAMPTZ |  | 불가 |  |
| `start_at` | 실제 시작 시각 (IN_PROGRESS·DONE일 때만 값이 있음) | TIMESTAMPTZ |  | 허용 |  |
| `end_at` | 실제 종료 시각 (DONE일 때만 값이 있음) | TIMESTAMPTZ |  | 허용 |  |
| `status` | 상태: SCHEDULED(예정) / IN_PROGRESS(진행 중) / DONE(완료) / CANCELLED(예정 취소) | VARCHAR(12) |  | 불가 | `'SCHEDULED'` |

**equipment_status_history** (장비 상태 변경 이력)

| 컬럼 | 의미 | 자료형 | 키 | NULL | 기본값 |
|---|---|---|---|---|---|
| `history_id` | 이력 번호 | BIGSERIAL | PK | 불가 | 자동 증가 |
| `equipment_id` | 대상 장비 | INT | FK → equipment | 불가 |  |
| `old_status` | 변경 전 상태 | VARCHAR(12) |  | 불가 |  |
| `new_status` | 변경 후 상태 | VARCHAR(12) |  | 불가 |  |
| `changed_by` | 변경한 사용자 | INT | FK → app_user | 불가 |  |
| `changed_at` | 변경 시각 | TIMESTAMPTZ |  | 불가 | `now()` |
| `reason` | 변경 사유 | VARCHAR(200) |  | 허용 |  |

#### 4.2.2 관계 스키마와 정규화 근거

**관계 스키마** (굵게 = 기본키, *기울임* = 외래키)

- app_user(**user_id**, login_id, password_hash, name, role, department, is_active, created_at)
- equipment_type(**type_code**, type_name, description)
- equipment(**equipment_id**, equipment_code, *type_code*, name, location, status, installed_at, updated_at)
- operator_qualification(***user_id***, ***type_code***, **certified_at**, expires_at, *certified_by*)
- reservation(**reservation_id**, *equipment_id*, *user_id*, start_at, end_at, purpose, status, *reviewed_by*, reviewed_at, *cancelled_by*, *cancelled_by_maintenance_id*, cancel_reason, created_at, updated_at)
- operation_log(**operation_id**, *reservation_id*, started_at, ended_at, wafer_count, result, note)
- maintenance(**maintenance_id**, *equipment_id*, *engineer_id*, maint_type, description, planned_start_at, planned_end_at, start_at, end_at, status)
- equipment_status_history(**history_id**, *equipment_id*, old_status, new_status, *changed_by*, changed_at, reason)

**함수 종속 (FD)**

| 테이블 | 함수 종속 | 후보키 |
|---|---|---|
| app_user | user_id → login_id, password_hash, name, role, department, is_active, created_at<br>login_id → user_id | user_id, login_id |
| equipment_type | type_code → type_name, description<br>type_name → type_code | type_code, type_name |
| equipment | equipment_id → equipment_code, type_code, name, location, status, installed_at, updated_at<br>equipment_code → equipment_id | equipment_id, equipment_code |
| operator_qualification | (user_id, type_code, certified_at) → expires_at, certified_by<br>(user_id, type_code, expires_at) → certified_at, certified_by — 기간 겹침 금지 `EXCLUDE` 때문에 같은 사용자·종류에서 만료일이 같은 두 행은 존재할 수 없다 | (user_id, type_code, certified_at), (user_id, type_code, expires_at) |
| reservation | reservation_id → equipment_id, user_id, start_at, end_at, purpose, status, reviewed_by, reviewed_at, cancelled_by, cancelled_by_maintenance_id, cancel_reason, created_at, updated_at<br>cancelled_by_maintenance_id → equipment_id (값이 있는 행에서만 — 복합 FK로 강제, 아래 '통제된 예외') | reservation_id |
| operation_log | operation_id → reservation_id, started_at, ended_at, wafer_count, result, note<br>reservation_id → operation_id | operation_id, reservation_id |
| maintenance | maintenance_id → equipment_id, engineer_id, maint_type, description, planned_start_at, planned_end_at, start_at, end_at, status | maintenance_id |
| equipment_status_history | history_id → equipment_id, old_status, new_status, changed_by, changed_at, reason | history_id |

**정규형 판정** (v2)

- **1NF**: 모든 컬럼이 원자값이다. 작업자의 자격 여러 개를 `app_user`에 "ETCH,CMP"처럼 넣지 않고 `operator_qualification`의 행으로 나눴다.
- **2NF**: 복합키가 있는 테이블은 `operator_qualification` 하나다. `expires_at`, `certified_by`는 (user_id, type_code, certified_at) 전체에 종속된다. v1의 키 (user_id, type_code)는 갱신하면 옛 행을 덮어써 과거 자격 기간이 사라졌기 때문에, 취득일을 키에 넣어 갱신 이력을 행으로 남기도록 바꿨다.
- **3NF·BCNF** (테이블별 판정):
  - `app_user`, `equipment_type`, `equipment`, `operation_log`, `equipment_status_history`, `operator_qualification`: 모든 결정자가 후보키다 → BCNF. (`operator_qualification`의 두 번째 후보키 (user_id, type_code, expires_at)는 기간 겹침 금지 제약에서 나온다.)
  - `maintenance`: 순수 함수 종속은 maintenance_id → 나머지뿐이다. 다만 `status`는 `start_at`·`end_at`의 NULL 여부와 CHECK 2개(`ck_maintenance_start_state`, `ck_maintenance_end_state`)로 묶여 있다(IN_PROGRESS ⇔ 시작만 있음, DONE ⇔ 시작·종료 모두 있음). SCHEDULED와 CANCELLED는 둘 다 NULL이라 시각만으로 구분되지 않으므로 (start_at, end_at) → status는 함수 종속이 아니다. 그래도 일부 상태에서 값이 시각에서 유도되는 **의도적 중복**이라 아래 표에 두고 CHECK로 일치를 강제한다. (v1에는 상태가 2개뿐이어서 end_at → status가 항상 성립했고 엄밀히는 3NF 위반이었다.)
  - `reservation`: 키는 reservation_id 하나이지만 **통제된 예외 1건**이 있다. 취소 원인 유지보수가 있는 행에서는 cancelled_by_maintenance_id → equipment_id가 성립해, 키가 아닌 속성이 다른 비키 속성을 결정하는 이행 종속이다(엄밀히는 3NF 위반). 일부러 허용했다: 복합 FK `(cancelled_by_maintenance_id, equipment_id)`가 "취소 원인 유지보수는 그 예약과 같은 장비의 것"을 DB가 직접 강제하게 하려는 설계다. 단일 FK + 프로그램 검사로 바꾸면 정규형은 깔끔해지지만, 다른 장비의 유지보수를 원인으로 기록하는 오류를 DB가 막지 못한다(TEST-22에서 거부를 확인).
  - 제거한 이행 종속(설계 중 판단): `equipment`에 종류 이름을 넣으면 equipment_id → type_code → type_name이 생긴다 → `equipment_type` 분리. `operation_log`에 장비·사용자를 넣으면 operation_id → reservation_id → equipment_id, user_id가 생긴다 → 넣지 않고 `reservation`과 JOIN. `reservation`에 신청자 이름·부서를 넣으면 reservation_id → user_id → name이 생긴다 → 넣지 않음.
- **데이터로 확인한 결과**: 시드 데이터(예약 1,597행 등)에서 SQL로 "한 컬럼이 다른 컬럼을 결정하는가"를 모든 컬럼 쌍에 대해 조사했다. 키가 아닌 컬럼끼리 우연히 성립하는 종속이 나왔다(예: `operation_log`의 wafer_count → result, `reservation`의 status → reviewed_by, 시드에 취소 원인 유지보수가 없어 모든 컬럼이 cancelled_by_maintenance_id를 '결정'함). 모두 표본이 작거나 값이 거의 NULL인 데서 오는 우연이고 업무 의미가 없어 종속으로 보지 않았다. 반대로 `maintenance`의 (start_at, end_at) → status는 시드에 SCHEDULED·CANCELLED 행이 없어 성립해 보이지만 업무상 성립하지 않는다. 데이터는 종속을 반박할 수만 있고 증명하지는 못하므로 최종 판단은 업무 의미와 제약조건으로 했다.
- **비정규화(의도적 중복)와 위험 관리**

| 중복 항목 | 이유 | 위험 | 대응 |
|---|---|---|---|
| `equipment.status` | DOWN처럼 다른 테이블로 표현되지 않는 상태가 있고, 모든 쓰기 트랜잭션이 잠그는 "직렬화 지점"이자 빠른 상태 조회용 | 가동 기록·유지보수 기록과 상태가 어긋날 수 있음 (예: 유지보수 진행 중인데 IDLE) | 상태 변경은 항상 해당 업무와 같은 트랜잭션에서, 조건부 `UPDATE … WHERE status = 이전값`으로 하고 `equipment_status_history`를 함께 기록. 시드 데이터에서 장비 상태와 진행 중 유지보수·가동 기록의 불일치 0건을 확인 |
| `maintenance.status` ↔ `start_at`·`end_at` | "진행 중 1건" 부분 UNIQUE 인덱스와 조회 조건을 단순하게 | 시각과 어긋날 수 있음 | `ck_maintenance_start_state`, `ck_maintenance_end_state`로 DB가 일치를 강제 |
| `reservation.status`(COMPLETED) ↔ `operation_log` 종료 | 완료 예약을 가동 기록 JOIN 없이 걸러내기 위해 | 가동 기록은 종료됐는데 예약이 APPROVED로 남을 수 있음 | 가동 종료 트랜잭션에서 두 테이블을 함께 갱신. 시드에서 COMPLETED 1,432건 = 종료된 가동 기록 1,432건 |
| `equipment_status_history.old_status` | 이력 한 행만 읽어도 어떤 변경인지 보이도록 직전 상태를 함께 저장 | 직전 행의 new_status와 어긋날 수 있음 | 상태 변경은 이전 상태를 조건으로 한 UPDATE와 같은 트랜잭션에서 기록. 시드에서 장비별 이력의 연결이 끊긴 곳 0건을 확인 |
| `reservation.equipment_id` ↔ `cancelled_by_maintenance_id` | 위 '통제된 예외' | 다른 장비의 유지보수가 연결될 수 있음 | 복합 FK (TEST-22) |

- **DB가 직접 보장하지 못하고 프로그램이 보장하는 규칙**: BR-2의 "시작은 현재 이후", BR-3(예약과 유지보수처럼 서로 다른 테이블의 시간 겹침은 CHECK·EXCLUDE로 표현할 수 없음), BR-6의 시간 창·장비 IDLE 조건, BR-8(상태 변경 시 이력 기록), BR-9의 가동 시점 자격 확인. 이 규칙들은 모든 쓰기를 `run_transaction()`과 장비 행 잠금 안에서 하도록 해 지키며, psql로 직접 수정하면 깨질 수 있다.

### 4.3 트랜잭션·동시성 처리

**공통 원칙**

1. 격리 수준은 PostgreSQL 기본값 **READ COMMITTED**를 쓰고, 경쟁 구간은 **행 잠금**으로 직렬화한다. 같은 장비에 대한 쓰기 작업은 첫 문장에서 장비 행을 `FOR UPDATE`로 잠그므로, 잠금을 얻은 뒤 실행하는 다음 문장들은 앞선 트랜잭션의 커밋 결과를 본다.
2. 잠금 순서를 "장비 → 예약/유지보수/가동 기록"으로 통일해 교착 상태를 피한다. 그래도 `40P01`(deadlock), `55P03`(lock_timeout 5초)이 나면 ROLLBACK 후 최대 3번 재시도한다 (`run_transaction`). 한 트랜잭션은 장비 한 대만 잠그므로 정상 업무 흐름에서는 장비 행끼리의 교착이 생기지 않는다. 그래도 예방이 실제로 효과가 있는지 TEST-15에서 반대 순서 잠금(교착 발생)과 같은 순서 잠금(대기만 발생)을 비교해 확인한다.
3. 상태 변경은 조건부 `UPDATE … WHERE status = '기대 상태'`로 하고 영향받은 행 수를 확인한다 (0행이면 다른 트랜잭션이 먼저 바꾼 것 → ROLLBACK).
4. 마지막 방어선은 DB 제약조건이다: `EXCLUDE`(중복 예약, 예정 유지보수 겹침, 자격 기간 겹침), 부분 `UNIQUE`(진행 중 유지보수 1건), `UNIQUE(reservation_id)`(중복 가동 기록), 복합 FK(취소 원인 유지보수의 장비 일치), `CHECK`(BR-10).
5. 오류·Ctrl+C·연결 끊김이면 COMMIT이 실행되지 않으므로 전부 ROLLBACK된다. 시연용 `--hold N`, `--fail-at 단계` 옵션으로 중단·오류를 재현한다.

| 작업 | 트랜잭션 범위 (포함되는 질의 ID) | 격리 수준 · 잠금 방식 | 사용 이유 |
|---|---|---|---|
| 예약 신청 (FUNC-06) | QRY-29, 06, 30, 09, 10, 11 | READ COMMITTED + 장비 행 `FOR UPDATE` + EXCLUDE 제약 | 겹침 확인과 INSERT 사이에 다른 예약이 끼어드는 것을 막아 중복 예약 방지 (SC-02) |
| 예약 승인·반려 (FUNC-07) | QRY-29, 12, 13, 09, 14 / QRY-29, 12, 33 | READ COMMITTED + 장비 행 `FOR UPDATE OF e` + 조건부 UPDATE | 유지보수 등록과 동시에 일어나도 유지보수 중 승인 불가 (SC-03). 반려는 대기 상태만 |
| 예약 취소 (FUNC-08) | QRY-29, 12, 15 | 장비 행 잠금 + 조건부 UPDATE(가동 기록이 없을 때만) | 가동 시작과 취소가 동시에 일어나 "취소됐는데 가동 중"이 되는 것을 방지 |
| 가동 시작 (FUNC-10) | QRY-29, 12, 13, 30, 17, 07, 08 | 장비 → 예약 순서 행 잠금 | 가동 기록·장비 상태·이력 3개 테이블을 원자적으로 변경, 같은 예약 이중 시작 방지 |
| 가동 종료 (FUNC-11) | QRY-29, 12, 13, 18, 19, 07, 08 | 장비 행 잠금 + 조건부 UPDATE | 가동 기록·예약 완료·장비 상태·이력 4개 변경을 원자적으로 |
| 유지보수 즉시 시작 (FUNC-13) | QRY-29, 06, 21, 22, 10, 07, 08 | 장비 행 잠금 + 부분 UNIQUE 인덱스 | 유지보수 등록·겹치는 예약 취소·상태 변경을 한 번에. 가동 기록이 있는 예약은 취소하지 않고 거부. 중단 시 전체 롤백 (SC-03, SC-04) |
| 유지보수 예정 등록 (FUNC-22) | QRY-29, 06, 09, 34, 22, 10 | 장비 행 잠금 + 예정 행 `EXCLUDE` | 예정 등록과 겹치는 예약 취소를 한 번에. 장비 상태는 바꾸지 않음 |
| 예정 유지보수 시작 (FUNC-23) | QRY-29, 23, 35, 22, 10, 07, 08 | 장비 행 잠금 + 조건부 UPDATE(status=SCHEDULED) | 시작·예약 취소·장비 MAINTENANCE 전환·이력을 원자적으로 |
| 예정 유지보수 취소 (FUNC-24) | QRY-29, 23, 36 | 장비 행 잠금 + 조건부 UPDATE(status=SCHEDULED) | 예정만 취소. 이미 취소된 예약은 복구하지 않음 |
| 유지보수 완료 (FUNC-14) | QRY-29, 23, 24, 07, 08 | 장비 행 잠금 + 조건부 UPDATE | 유지보수 완료와 장비 IDLE 복귀를 원자적으로 |
| 장비 상태 변경 (FUNC-05) | QRY-29, 06, 07, 08 | 장비 행 잠금 | 상태와 이력이 항상 함께 남도록 |
| 작업자 자격 등록·갱신 (FUNC-20) | QRY-29, 37, 31 | 단일 문장 UPSERT (`INSERT … ON CONFLICT (user_id, type_code, certified_at) DO UPDATE`) | 두 관리자가 같은 자격을 동시에 등록해도 오류 없이 1행만 남음(TEST-14, 나중에 커밋한 값). 새 취득일은 새 행, 기간 겹침은 `EXCLUDE`가 거부 |
| 조회·통계 | 단일 SELECT | READ COMMITTED (잠금 없음) | MVCC로 쓰기 작업을 막지 않고 일관된 스냅샷 조회 |

> SERIALIZABLE 대신 행 잠금을 고른 이유: 경쟁 대상이 "장비 한 대"로 명확해 잠금 범위가 작고, SERIALIZABLE은 직렬화 실패(40001) 재시도가 잦아질 수 있어 시연·설명이 더 복잡하다.

### 4.4 인덱스

| 인덱스 | 테이블(컬럼) | 사용하는 질의 ID | 이유 |
|---|---|---|---|
| `ex_reservation_no_overlap` (GiST, EXCLUDE가 생성) | reservation(equipment_id, tstzrange(start_at,end_at)) — 대기·승인 행만 | QRY-04, 10, 22 | 중복 예약 금지와 동시에 "이 장비의 이 시간과 겹치는 예약" 검색을 인덱스로 처리 |
| `uq_maintenance_in_progress` (부분 UNIQUE) | maintenance(equipment_id) WHERE status='IN_PROGRESS' | QRY-09, 21, 35 | 진행 중 유지보수 1건 보장 + 진행 중 유지보수 빠른 조회 |
| `ex_maintenance_scheduled_no_overlap` (GiST, EXCLUDE가 생성) | maintenance(equipment_id, tstzrange(planned_start_at, planned_end_at)) — 예정 행만 | QRY-09, 34 | 같은 장비의 예정 유지보수 겹침 금지와 겹침 검색 |
| `idx_reservation_user_start` | reservation(user_id, start_at DESC) | QRY-16, 20 | 사용자별 예약·사용 내역(최신순) |
| `idx_reservation_equipment_start` | reservation(equipment_id, start_at DESC) | QRY-02, 16 | 장비별 예약 현황, 다음 예약 시각 |
| `idx_reservation_pending` (부분) | reservation(created_at) WHERE status='PENDING' | QRY-16 (승인 대기 목록) | 전체 예약 중 대기 건은 소수라 작은 부분 인덱스로 충분 |
| `idx_operation_started_at` | operation_log(started_at) | QRY-27, 28 | 기간별 통계 범위 검색 |
| `idx_maintenance_equipment_start` | maintenance(equipment_id, planned_start_at DESC) | QRY-25 | 장비별 유지보수 이력(예정 포함) |
| `idx_status_history_equipment` | equipment_status_history(equipment_id, changed_at DESC) | QRY-26 | 장비별 상태 이력(가장 큰 이력 테이블) |
| `idx_equipment_type` | equipment(type_code) | QRY-02, 03, 04 | FK 컬럼 조회·조인 |
| PK `operator_qualification(user_id, type_code, certified_at)` | operator_qualification(user_id, type_code, certified_at) | QRY-30, 31 | 자격 확인(앞 두 컬럼으로 조회)·UPSERT 충돌 판정(같은 취득일) |
| `ex_qualification_no_overlap` (GiST, EXCLUDE가 생성) | operator_qualification(user_id, type_code, daterange(certified_at, expires_at)) | QRY-31 | 같은 사용자·종류의 자격 기간 겹침 금지 |
| `idx_qualification_expires` | operator_qualification(expires_at) | QRY-32 | 만료 예정 자격 조회 |

**실행 계획 측정 결과** (TEST-12, 2026-12-19 20:19 KST `tests/run_all.sh` 실행)

- 환경: 서버 PostgreSQL 16.14(<서버주소>:<포트>), `tests/seed_perf.sql`로 예약·가동 이력 각 100,000행 추가(예약 총 101,597행), `tests/explain_compare.sql` — 인덱스를 `DROP`한 트랜잭션 안에서 `EXPLAIN (ANALYZE, BUFFERS)` 후 `ROLLBACK`(전), 정상 상태에서 같은 질의(후).
- 각 사례를 **1회씩** 실행한 값이다. 계획에 적었던 "5회 중앙값" 측정은 하지 않았으므로 시간은 대략적인 비교로만 본다. 측정 후 `seed_perf.sql`의 `cleanup`으로 PERF 행을 지웠다.
- 스캔 열에는 실행 계획에 나타난 테이블·인덱스 접근 방식만 적었다(작은 테이블 `equipment`·`app_user`의 Seq Scan 포함).

| 사례 | 비교한 인덱스 | 전 (해당 인덱스 제거) | 시간 | 후 (인덱스 있음) | 시간 |
|---|---|---|---|---|---|
| 사례 1. 장비별 예약 현황 (QRY-16) | idx_reservation_equipment_start | Seq Scan on equipment, Seq Scan on reservation | 7.264 ms | Seq Scan on equipment, Bitmap Index Scan on idx_reservation_equipment_start | 0.202 ms |
| 사례 2. 사용자별 예약 내역 | idx_reservation_user_start | Seq Scan on app_user, Seq Scan on reservation | 8.285 ms | Seq Scan on app_user, Index Scan using idx_reservation_user_start | 0.057 ms |
| 사례 3. 승인 대기 목록 (부분 인덱스) | idx_reservation_pending | Bitmap Index Scan on ex_reservation_no_overlap | 0.612 ms | Index Scan using idx_reservation_pending | 0.023 ms |
| 사례 4. 월별·장비 종류별 통계 (QRY-28) | idx_operation_started_at | Seq Scan on reservation, Seq Scan on operation_log, Seq Scan on equipment, Seq Scan on equipment_type | 26.441 ms | Seq Scan on reservation, Index Scan using idx_operation_started_at, Seq Scan on equipment, Seq Scan on equipment_type | 21.426 ms |
| 사례 5. 예약 시간 겹침 확인 (QRY-10) | ex_reservation_no_overlap | Seq Scan on equipment, Bitmap Index Scan on idx_reservation_equipment_start | 2.613 ms | Index Scan using ex_reservation_no_overlap, Seq Scan on equipment | 0.060 ms |

- 사례 4(월별 통계)는 이 질의가 기간 안의 가동 기록 전부를 읽는 집계라 인덱스를 써도 시간이 크게 줄지 않았다.
- 시드(예약 1,597행)만 있을 때의 확인 예: QRY-10 → `Index Scan using ex_reservation_no_overlap`, QRY-16 → `idx_reservation_user_start`, QRY-28 → `idx_operation_started_at`.

### 4.5 실행 환경과 초기화 절차

- PostgreSQL 버전: 16 (서버 16.14; 확장 `btree_gist`, `pgcrypto` — 둘 다 PostgreSQL 13부터 trusted 확장이라 DB 소유자 권한으로 설치 가능)
- Python 3.12, Flask 3.1.3, psycopg 3.3.10 (`python3 -m venv .venv && .venv/bin/pip install -r src/requirements.txt`). 문서 갱신용 `openpyxl`은 이 가상환경에만 따로 설치했고 `requirements.txt`에는 넣지 않았다.
- 접속: 서버 `<서버주소>`, 포트 `<포트>`, 사용자·DB 이름 = `<본인 아이디>`. 다른 DB는 만들지 않고 본인 DB 안의 테이블 8개만 쓴다. 주소·포트·아이디는 `.env`(`.env.example` 참고: PGHOST·PGPORT·PGUSER·PGDATABASE)나 같은 이름의 환경변수로 주고, 비밀번호는 소스에 넣지 않고 `~/.pgpass`(chmod 600)에 둔다:
  ```
  <서버주소>:<포트>:<DB 이름>:<사용자>:<비밀번호>
  ```
  로그인 계정(시연 계정, 모든 시드 계정 비밀번호 `pass1234`)은 환경변수로 넘긴다:
  ```bash
  export EQ_USER=op_kim EQ_PASSWORD=pass1234
  ```
- 연결은 명령줄은 프로그램 한 번 실행에 1개, 웹은 요청마다 1개만 열고(연결 풀 없음, 웹은 waitress 스레드 4개) 시간대는 접속 시 `Asia/Seoul`로 설정한다.
- 스키마 생성: `psql -h <서버주소> -p <포트> -U <본인 아이디> -d <본인 아이디> -v ON_ERROR_STOP=1 -f sql/schema.sql` (DBeaver에서는 SQL 편집기로 파일을 열고 "스크립트 실행" Alt+X)
- 초기 데이터 입력: `psql -h <서버주소> -p <포트> -U <본인 아이디> -d <본인 아이디> -v ON_ERROR_STOP=1 -f sql/seed.sql` (난수 시드 고정 → 매번 같은 데이터)
- 프로그램 실행: 명령줄 `python src/app.py --help`, 웹은 `.venv/bin/python src/web.py` (웹 설정·접속과 시연 실행 명령은 README.md의 3·4번 항목)
- 테스트: `tests/run_all.sh`(TEST-01~15 + 정합성 점검), `python tests/test_v2.py`(TEST-16~22), `python tests/test_web.py`(TEST-23~32), `python tests/test_env.py`(TEST-33), `bash tests/concurrent_reserve.sh`, 중단·롤백 시연 `bash demo/scene5.sh`
- 재실행: `schema.sql`이 8개 테이블을 지우고 다시 만들므로(스키마에 없는 테이블은 건드리지 않음) 두 스크립트를 다시 실행하면 처음 상태로 돌아간다. 테스트 스크립트 중 `run_spec_tests.py`·`test_v2.py`는 데이터를 COMMIT하므로 끝난 뒤 이 두 스크립트로 초기화한다(`run_spec_tests.py`는 스스로 초기화한다). tests/reset.sh로도 시드 상태로 복원할 수 있다.

### 4.6 UML 다이어그램

#### 4.6.1 유스케이스 다이어그램

```mermaid
flowchart LR
    OP["👤 작업자<br/>(OPERATOR)"]
    EN["👤 설비 엔지니어<br/>(ENGINEER)"]

    subgraph SYS["반도체 장비 예약·운영 관리 시스템"]
        UC0([로그인])
        UC1([장비 검색 / 사용 가능 장비 조회])
        UC2([예약 신청])
        UC3([예약 취소])
        UC4([예약 현황 조회])
        UC5([가동 시작 기록])
        UC6([가동 종료 기록])
        UC7([사용 이력 조회])
        UC8([유지보수 등록])
        UC9([유지보수 완료])
        UC10([유지보수·상태 이력 조회])
        UC11([장비 상태 변경 IDLE↔DOWN])
        UC12([예약 승인 / 반려])
        UC13([장비 등록])
        UC14([기간별 사용 통계 조회])
        UC15([겹치는 예약 자동 취소])
        UC16([작업자 자격 등록·갱신])
        UC17([자격 현황·만료 예정 조회])
        UC18([장비 사용 자격 확인])
    end
    AD["👤 관리자<br/>(ADMIN)"]

    OP --- UC0 & UC1 & UC2 & UC3 & UC4 & UC5 & UC6 & UC7
    EN --- UC0 & UC1 & UC4 & UC7 & UC8 & UC9 & UC10 & UC11
    UC0 & UC1 & UC3 & UC4 & UC7 & UC10 & UC12 & UC13 & UC14 & UC16 & UC17 --- AD
    UC8 -. "«include»" .-> UC15
    UC2 -. "«include»" .-> UC18
    UC5 -. "«include»" .-> UC18
    UC2 -. "«include»" .-> UC0
```

> Mermaid에는 UML 유스케이스 전용 문법이 없어 flowchart로 그렸습니다. > 보고서의 유스케이스 그림은 같은 기능을 연구원(작업자)·점검 담당자(설비 엔지니어)·운영 담당자(관리자)로 표기한 간략판이다. 둥근 상자가 유스케이스, 점선이 «include» 관계입니다. (유지보수 등록에는 항상 겹치는 예약 자동 취소가, 예약 신청과 가동 시작에는 항상 장비 사용 자격 확인이 포함되며, 모든 기능은 로그인이 전제입니다. 그림이 복잡해지지 않도록 로그인 include는 예약 신청 하나만 표시했습니다.)

#### 4.6.2 시퀀스 다이어그램 ① — 예약 신청과 동시 요청 (SC-01, SC-02)

```mermaid
sequenceDiagram
    autonumber
    actor A as 작업자 A (op_kim)
    actor B as 작업자 B (op_han)
    participant P as 응용 프로그램 (app.py)
    participant DB as PostgreSQL

    A->>P: reserve create ETCH-03 12-22 09:00~12:00
    P->>DB: BEGIN (READ COMMITTED)
    P->>DB: SET LOCAL lock_timeout='5s' (QRY-29)
    P->>DB: SELECT … FROM equipment WHERE equipment_code='ETCH-03' FOR UPDATE (QRY-06)
    DB-->>P: equipment_id=3, type_code=ETCH, status=IDLE (행 잠금 획득)
    B->>P: reserve create ETCH-03 12-22 10:00~11:00 (거의 동시에)
    P->>DB: BEGIN / SELECT … FOR UPDATE (QRY-06)
    Note over DB: B의 트랜잭션은 A가 끝날 때까지 대기
    P->>DB: [A] op_kim의 ETCH 자격 확인 (QRY-30) → 유효
    P->>DB: [A] 유지보수 겹침 확인 (QRY-09) → 0행
    P->>DB: [A] 예약 겹침 확인 (QRY-10) → 0행
    P->>DB: [A] INSERT INTO reservation … (QRY-11)
    P->>DB: [A] COMMIT
    DB-->>P: [A] reservation_id=1598, PENDING
    P-->>A: 예약 신청 완료 (승인 대기)
    DB-->>P: [B] 잠금 획득 (A 커밋 후)
    P->>DB: [B] 예약 겹침 확인 (QRY-10) → 1598과 겹침
    P->>DB: [B] ROLLBACK
    P-->>B: 오류: 이미 예약된 시간대 (1598번)
    Note over P,DB: 만약 프로그램이 잠금을 빠뜨려도<br/>EXCLUDE 제약조건이 두 번째 INSERT를 거부 (SQLSTATE 23P01)
```

#### 4.6.3 시퀀스 다이어그램 ② — 유지보수 등록과 예약 승인 동시 발생, 중단 시 롤백 (SC-03, SC-04)

```mermaid
sequenceDiagram
    autonumber
    actor E as 엔지니어 (eng_park)
    actor M as 관리자 (admin)
    participant P as 응용 프로그램 (app.py)
    participant DB as PostgreSQL

    E->>P: maint start ETCH-01 --type REPAIR --hours N
    P->>DB: BEGIN, SET LOCAL lock_timeout='5s' (QRY-29)
    P->>DB: SELECT … FROM equipment WHERE equipment_code='ETCH-01' FOR UPDATE (QRY-06)
    DB-->>P: status=IDLE (잠금 획득)
    M->>P: reserve approve 1595
    P->>DB: BEGIN, SELECT e.* … JOIN reservation … FOR UPDATE OF e (QRY-12)
    Note over DB: 같은 장비 행이므로 승인 트랜잭션 대기
    P->>DB: [E] INSERT INTO maintenance … (QRY-21)
    P->>DB: [E] UPDATE reservation SET status='CANCELLED', cancelled_by_maintenance_id=… 겹치는 예약, 가동 기록 있는 예약 제외 (QRY-22)
    P->>DB: [E] 남은 겹침 확인 (QRY-10) → 0행
    P->>DB: [E] UPDATE equipment SET status='MAINTENANCE' (QRY-07)
    P->>DB: [E] INSERT INTO equipment_status_history (QRY-08)
    alt 정상 진행
        P->>DB: [E] COMMIT
        P-->>E: 유지보수 #38 시작, 예약 2건 자동 취소
        DB-->>P: [M] 잠금 획득
        P->>DB: [M] 예약 조회 (QRY-13) → status=CANCELLED
        P->>DB: [M] ROLLBACK
        P-->>M: 오류: 대기 상태 예약이 아님 (유지보수로 자동 취소됨)
    else 커밋 전에 Ctrl+C 또는 연결 끊김
        P->>DB: [E] ROLLBACK (프로그램) / 서버가 세션 종료를 감지해 자동 ROLLBACK
        P-->>E: 중단됨 — 변경 사항 없음
        Note over DB: maintenance 행, 예약 취소, 상태 변경, 이력이 모두 반영되지 않음
        DB-->>P: [M] 잠금 획득 → 1595는 여전히 PENDING → 정상 승인
    end
```

### 4.7 검증 계획과 결과

각 테스트는 **입력 · 기대 결과 · 실제 결과 · 실행 후 DB 상태**를 확인하며, 명세서(SemiDB_spec.xlsx) Test 시트에 TEST-01~33의 기대 결과와 실제 결과를 적었다. 실제 결과는 아래 스크립트를 실행해 얻은 값이다(결과 파일: `tests/spec_results.json`, `tests/v2_results.json`).

| 구분 | 내용 | 관련 테스트 |
|---|---|---|
| 정상 | 예약 → 승인 → 가동 시작·종료 후 4개 테이블 변화 확인 | TEST-01 |
| 무결성 위반 | 중복 키, 없는 FK, 허용되지 않는 값(역순 시간, 12시간 초과, 승인자 없는 승인 등), 자격 없음·만료·기간 겹침, 다른 장비의 유지보수 연결 | TEST-03, 09, 10, 13, 18, 20, 22 |
| 동시성 | 같은 장비·시간에 동시 요청 2건 및 10건 / 유지보수 등록과 승인 동시 발생 / 자격 동시 갱신 | TEST-02, 04, 05, 14 |
| 실패 복구 | Ctrl+C, 연결 강제 종료, 오류 주입(`--fail-at`) 후 전체 롤백 확인 | TEST-06, 07, 08, 21 |
| 교착 상태 | 두 세션이 장비 두 대를 반대 순서로 잠가 교착 유발 → `40P01`로 한쪽 중단·재실행 성공 / 같은 순서는 대기만 발생 / `run_transaction` 재시도 | TEST-15 |
| 예정 유지보수 | 예정 등록·차단·시작·취소, 가동 중 예약 보호, 지연된 유지보수 | TEST-16, 17, 19, 22 |
| 성능 | 대용량 데이터에서 인덱스 전후 실행 계획·시간 비교 | TEST-12 |

**검증 결과** (최종 실행: 2026-12-19 20:10~20:19 KST — TEST-01~15·정합성 점검 check.sql 20/20 `tests/run_all.sh`(2026-12-19 20:19 KST, `logs/20261219_111909_specfix_run_all.log`, `docs/results/20261219_111910_test_log.txt`), TEST-16~22 `tests/test_v2.py` 97/97, TEST-23~32 `tests/test_web.py` 219/219, TEST-33 `tests/test_env.py` 21/21, 그 밖의 로그 `logs/20261219_111040_demoenv_*`; 서버 PostgreSQL 16.14)

| 테스트 | 내용 | 결과 | 실행 도구 |
|---|---|---|---|
| TEST-01 | 정상 흐름: 가동 가능 장비 조회 → 예약 → 승인 → 가동 시작·종료 (4개 테이블 변화 확인) | 통과 | `tests/run_spec_tests.py` |
| TEST-02 | 동시성: 같은 장비·시간 2건 동시 예약 → 1건 성공 | 통과 | `tests/run_spec_tests.py` |
| TEST-03 | DB 최종 방어선: 잠금 없이 겹치는 INSERT → EXCLUDE 위반 23P01 | 통과 | `tests/run_spec_tests.py` |
| TEST-04 | 동시성·부하: 같은 슬롯 10건 동시 → 성공 1·실패 9·교착 없음 | 통과 | `tests/run_spec_tests.py` |
| TEST-05 | 동시성: 긴급 수리 시작과 예약 승인 동시 → 겹치는 예약 자동 취소(원인 FK), 승인 거부 | 통과 | `tests/run_spec_tests.py` |
| TEST-06 | 중단: 유지보수 시작 도중 Ctrl+C(SIGINT) → ROLLBACK, 잠금 해제 | 통과 | `tests/run_spec_tests.py` |
| TEST-07 | 중단: 클라이언트 강제 종료(SIGKILL) → 서버가 미커밋 트랜잭션 폐기 | 통과 | `tests/run_spec_tests.py` |
| TEST-08 | 오류 주입: `--fail-at cancel` → ROLLBACK, 잘못된 단계명은 실행 전 거부 | 통과 | `tests/run_spec_tests.py` |
| TEST-09 | 잘못된 입력 4종(프로그램 검사) + DB CHECK 직접 위반 | 통과 | `tests/run_spec_tests.py` |
| TEST-10 | DOWN·유지보수 중 장비 예약 거부, 가용 장비 조회에서 제외 | 통과 | `tests/run_spec_tests.py` |
| TEST-11 | 권한 없는 명령·잘못된 비밀번호·SQL 인젝션 문자열 | 통과 | `tests/run_spec_tests.py` |
| TEST-12 | 통계 가동률 검산(ETCH-01 가동 95.4h → 17.3%, 검산 17.3%)과 인덱스 전·후 실행 계획 비교(5개 사례) | 통과 | `tests/run_spec_tests.py` |
| TEST-13 | 자격 없음·만료 예약 거부, 갱신 후 성공, 역순 기간 거부 | 통과 | `tests/run_spec_tests.py` |
| TEST-14 | 동시성: 같은 자격 동시 등록 → 1행, 나중에 커밋한 값 | 통과 | `tests/run_spec_tests.py` |
| TEST-15 | 교착 상태 유발·감지·재시도, 같은 순서 잠금은 대기만 발생 | 통과 | `tests/run_spec_tests.py` |
| TEST-16 | 예정 유지보수: 등록·자동 취소·차단·시작·완료·취소 | 통과 (17/17) | `tests/test_v2.py` |
| TEST-17 | 가동 중 예약 보호, RUNNING 장비에서 begin 거부 | 통과 (10/10) | `tests/test_v2.py` |
| TEST-18 | 반려·취소 구분, BR-10 CHECK 위반 거부 | 통과 (21/21) | `tests/test_v2.py` |
| TEST-19 | 예정·지연된 진행 중 유지보수의 차단 구간(QRY-09, QRY-04) | 통과 (6/6) | `tests/test_v2.py` |
| TEST-20 | 자격 이력·기간 겹침 거부·QRY-30 경계·만료 예정 조회 | 통과 (23/23) | `tests/test_v2.py` |
| TEST-21 | `--fail-at` 단계명 검증 | 통과 (4/4) | `tests/test_v2.py` |
| TEST-22 | DB 제약: maintenance CHECK·EXCLUDE, 복합 FK, QRY-22의 가동 기록 제외 | 통과 (16/16) | `tests/test_v2.py` |
| TEST-23 | 웹 보안: 비로그인·권한 403·CSRF·외부 주소·로그인 실패 | 통과 (8/8) | `tests/test_web.py` |
| TEST-24 | 웹 장비: 검색·등록·수정·상태 변경·정렬·2페이지·상세 | 통과 (16/16) | `tests/test_web.py` |
| TEST-25 | 웹 예약: 신청·겹침·12시간·고장 장비·승인·반려·취소·복합 검색 | 통과 (16/16) | `tests/test_web.py` |
| TEST-26 | 웹 가동·유지보수·자격·사용자(비활성화·세션 차단) | 통과 (33/33) | `tests/test_web.py` |
| TEST-27 | 웹 통계: CSV = 업무 함수 = psql 원문(QRY-27·28) | 통과 (12/12) | `tests/test_web.py` |
| TEST-28 | 1차 개선: 쪽 번호 보정·필터 유지·정렬·오류 문구·신청 양식 | 통과 (41/41) | `tests/test_web.py` |
| TEST-29 | 일정 막대 JSON: 로그인·DB 일치·이름 숨김 | 통과 (14/14) | `tests/test_web.py` |
| TEST-30 | 엑셀 일괄 등록: 오류 유형·제한·권한·중간 행 실패 전체 롤백 | 통과 (37/37) | `tests/test_web.py` |
| TEST-31 | 2차 개선: 역할별 첫 화면·현황판·시간표 링크·수리 미리보기 | 통과 (40/40) | `tests/test_web.py` |
| TEST-32 | 웹 동시 신청 2건 → 1건, 요청마다 연결 1개 | 통과 (2/2) | `tests/test_web.py` |
| TEST-33 | 접속 정보: .env·PG* 읽기, 없으면 안내, 비밀번호 인자 없음, 데모 스크립트의 EQ_PASSWORD | 통과 (21/21) | `tests/test_env.py` |

**결과를 읽을 때 알아둘 점**

- TEST-05~08은 유지보수 `--hours`를 "시드의 12-21 예약(#1593·#1595)까지 덮는 시간"으로 계산해 실행했다(실행 시점에 따라 값이 다르며, 이번에는 115시간). 시연일(12-18 15:00)에는 72시간이면 같은 예약이 겹친다.
- TEST-01의 가동 시작은 예약 시간 창(시작 15분 전~종료) 안에서만 가능하므로 예약 시작을 "현재+10분"으로 잡아 실행했다.
- TEST-02·05·14는 터미널 두 개 대신 두 프로세스를 1초 간격으로 띄워 같은 상황을 만들었다. TEST-15는 DBeaver 수동 실험(`sql/deadlock_demo.sql`) 대신 psycopg 연결 2개로 같은 절차를 자동 실행했고, ④(재시도)는 첫 시도에 서버가 `ERRCODE 40P01` 예외를 내도록 해 재시도 로그를 확인했다.
- TEST-12의 실행 계획 비교는 사례당 1회 측정이다(4.4절).
- TEST-09·13의 "역순 기간"은 프로그램 검사가 먼저 거부하므로, 제약조건 이름(`ck_reservation_time`, `ck_reservation_max_duration`, `ck_qualification_period`)은 프로그램 검사를 우회한 직접 INSERT로 확인했다.
- 시험 결과 화면 캡처는 첨부하지 않고 실행 결과 텍스트를 위 JSON 파일에 남겼다. 웹 화면 예시는 1장의 그림을 참고한다.

## 5. 역할 분담

| 팀원 | 담당 |
|---|--|
| {본인} (1인 팀) | 전체: 요구사항 분석(REQ-01~16), ERD·정규화, 스키마·시드(`schema.sql`, `seed.sql`), 응용 프로그램(FUNC-01~24), 테스트(TEST-01~22), 문서 작성 |

## 6. 기타 메모

- 시연 시각에 따라 시드의 미래 예약(12-21~22) 날짜가 지나면 `seed.sql`의 해당 날짜만 바꾸면 된다.
- `--hold`, `--fail-at` 옵션은 시연·테스트 전용이며 기본값은 꺼져 있다. `--fail-at`의 단계명은 명령마다 정해져 있고(`app.py`의 `FAIL_STEPS`) 모르는 단계명은 실행 전에 거부한다.
- 명령줄(src/app.py)과 Flask 웹(src/web.py)이 같은 업무 로직을 쓴다.
