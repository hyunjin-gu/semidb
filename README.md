# 반도체 제조장비 예약·운영 관리 시스템 — 실행 안내

## 1. 주제와 주요 기능

SemiDB는 여러 연구실이 반도체 장비를 함께 쓰는 대학 공동기기센터의 내부 운영을 가정해 만든 장비 예약·운영 관리 시스템입니다. 엑셀 예약표와 메신저로 하던 예약·자격·점검 일정 대조를 예약 절차 안에서 처리하도록 했습니다. 같은 장비의 겹치는 시간대 신청은 접수 단계에서 1건만 승인 대기로 저장하고, 점검 등록 시 겹치는 대기·승인 예약은 자동 취소하며, 승인 여부는 담당자가 최종 판단합니다. 기관 자체 서버에 배포하는 것을 전제로 하고, 기존 장비 명단은 지원 양식에 맞춰 일괄 등록할 수 있습니다.

## 2. 실행 환경

PostgreSQL 16 · Python 3.12 · Flask 3.1.3 · psycopg 3.3.10.

## 3. 실행 절차

### 사전 준비: 설치와 DB 접속 정보 입력 (처음 한 번)

저장소 루트에서 Bash로 실행한다. 다음 블록의 프롬프트에 본인의 실습 DB 접속 정보를 입력한다. 비밀번호는 화면에 표시되지 않으며 파일에 저장하지 않는다. 이후 명령은 같은 터미널에서 실행한다. `~/.pgpass`를 이미 설정했다면 비밀번호 프롬프트에서 Enter를 누른다.

```bash
python3 -m venv .venv && .venv/bin/pip install -r src/requirements.txt
read -r -p 'DB 서버 주소: ' PGHOST
read -r -p 'DB 포트: ' PGPORT
read -r -p 'DB 사용자: ' PGUSER
read -r -p 'DB 이름: ' PGDATABASE
read -r -s -p 'DB 비밀번호: ' PGPASSWORD; printf '\n'
export PGHOST PGPORT PGUSER PGDATABASE PGPASSWORD
[ -n "$PGPASSWORD" ] || unset PGPASSWORD
```

### 스키마 생성 → 초기 데이터 입력

**본인의 제출용 실습 DB에서만 실행한다. 스키마를 다시 실행하면 기존 데이터가 초기화된다.**

```bash
psql -v ON_ERROR_STOP=1 -f sql/schema.sql && \
psql -v ON_ERROR_STOP=1 -f sql/seed.sql
```
스키마·시드 입력과 결과 확인을 한 번에 보려면(시연 영상 장면 1) 다음을 실행한다. 스키마를 다시 실행하므로 기존 데이터가 초기화된다.

```
bash demo/scene1.sh
```

확인할 결과: 테이블 8개 생성, 테이블별 행 수 조회, 마지막 정합성 점검(`sql/check.sql`)의 모든 `result`가 `OK`.

### 웹 설정 → 프로그램 실행

1. 웹 설정 파일이 없다면 `test -f .env || (umask 077; cp .env.example .env)`로 만든다. `.env`의 `FLASK_SECRET_KEY`와 사용 가능한 `WEB_PORT`를 설정한다. DB 비밀번호 및 `.env`는 커밋하지 않는다.
2. 서버에서 실행: `.venv/bin/python src/web.py` → `http://127.0.0.1:<WEB_PORT>` 에서 대기한다 (Ctrl-C로 종료).
3. 내 PC 브라우저로 보기: VS Code 하단 **"포트"(PORTS) 탭 → "포트 추가" → `WEB_PORT` 값 입력**. 전달된 주소 `http://localhost:<포트>`를 내 PC 브라우저에서 연다.
   (VS Code를 쓰지 않으면 `ssh -L <포트>:127.0.0.1:<포트> <서버>`.)
4. 웹 화면은 `src/templates/`의 템플릿과 `src/static/`의 정적 파일을 사용한다.

### 역할별 테스트 계정 (비밀번호는 모두 `pass1234`)
| 역할 | 계정 | 할 수 있는 것 |
|---|---|---|
| ADMIN | `admin` | 장비 등록·수정, 예약 승인·반려, 자격 등록, 사용자 관리·비활성화, 통계 |
| ENGINEER | `eng_park`, `eng_lee`, `eng_choi` | 장비 상태 변경, 유지보수 등록·시작·완료·취소 |
| OPERATOR | `op_kim`(ETCH·CMP), `op_han`(ETCH), `op_lee`(CVD·PVD), `op_jung`(CVD), `op_kang`(CVD·PVD), `op_yoon`(CMP·ETCH), `op_song`(LITHO) | 예약 신청·취소, 가동 시작·종료. 해당 종류 자격이 있는 장비만 예약 가능 |

## 4. 네 가지 시연 실행과 결과 확인

**본인의 제출용 실습 DB에서만 실행한다.** 시연 스크립트와 `demo/reset.sh`는 `sql/schema.sql`과 `sql/seed.sql`을 다시 실행해 DB를 시드 상태로 초기화한다. 모든 명령은 프로젝트 루트에서 실행한다.

### 공통 준비 (처음 한 번)

`.env`가 없다면 만들고 값을 채운다.

```
cp .env.example .env && chmod 600 .env
```

- 필수: `PGUSER`, `PGDATABASE`, `EQ_PASSWORD`(시연 계정 비밀번호, 위 계정 표 참고)
- `PGPASSWORD`는 `~/.pgpass`를 쓰면 비워 둔다.
- DB 서버가 `127.0.0.1:5433`이 아니면 `PGHOST`, `PGPORT`도 채운다.

장면 1·2·3·5(`scene1.sh`, `scene2.sh`, `scene3.sh`, `scene5.sh`)는 스크립트가 가상환경 활성화와 `.env` 읽기를 직접 하므로 추가 준비가 필요 없다. 각 단계는 명령이 화면에 표시된 뒤 **Enter를 누르면 실행**된다. 장면 4(동시 트랜잭션)만 터미널마다 아래 준비가 필요하다.

### 정상 실행 (신청 → 승인 → 가동 시작 → 종료)

```
bash demo/scene2.sh
```

확인할 결과: 마지막 단계의 조회에서 예약 상태 `COMPLETED`, ETCH-02 `IDLE`, 가동 기록 1건(웨이퍼 25장, 결과 `NORMAL`)이 보이고, 실행 전과 비교해 `reservation`·`operation_log`·`equipment_status_history`의 행 수가 늘어난다.

### 잘못된 입력

```
bash demo/scene3.sh
```

확인할 결과: 아래 8건이 모두 거부되고, 마지막 `reservation` 행 수가 실행 전과 같다.

- 앱 입력 검증: 종료 시각이 시작보다 빠름, 고장(DOWN) 장비 PVD-02 예약, 자격 없는 `op_jung`의 PVD-01 예약, SQL 인젝션 문자열 검색(0건)
- DB 제약 위반(psql 직접 실행): `ex_reservation_no_overlap`(겹치는 예약), `fk_reservation_cancel_maintenance`, `ck_reservation_cancel_actor`, `ck_reservation_review`

### 동시 트랜잭션

터미널 3개(A, B, C)를 열고 **각 터미널에서** 다음을 실행한다.

```
source .venv/bin/activate && set -a && source .env && set +a && source tests/pg_env.sh && D=$(TZ=Asia/Seoul date -d tomorrow +%F) && echo "D=$D"
```

터미널 A에서만 초기화를 한 번 실행한다.

```
bash demo/reset.sh
```

| 순서 | 터미널 | 명령 |
|---|---|---|
| 1 | A | `EQ_USER=op_kim python src/app.py reserve create ETCH-03 --from "$D 09:00" --to "$D 12:00" --purpose "동시 A" --hold 10` |
| 2 | B (A 실행 직후) | `EQ_USER=op_han python src/app.py reserve create ETCH-03 --from "$D 10:00" --to "$D 11:00" --purpose "동시 B"` |
| 3 | C (A가 10초 대기하는 동안) | `psql -c "SELECT pid, wait_event_type, pg_blocking_pids(pid) AS blocked_by, left(query,40) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid();"` |
| 4 | 아무 터미널 (둘 다 끝난 뒤) | `EQ_USER=admin python src/app.py reserve list --equip ETCH-03 --from "$D" --to "$D"` |

확인할 결과: A는 승인 대기로 접수되고, B는 A가 커밋한 뒤 겹침을 확인하고 롤백되어 거부된다. 3번 조회에서 B가 A에게 막혀 대기 중인 것이 보이고, 4번 목록에는 해당 시간대 예약이 1행만 있다.

자동 반복 검증은 다음 명령으로 한다. `[PASS]`가 나오면 성공 1건·DB 1행이다.

```
EQ_USERS="op_kim op_han" tests/concurrent_reserve.sh 5
```

유지보수 시작과 예약 승인이 동시에 일어나는 경우는 `demo/scene4_commands.txt`의 4-2에 있다.

### 실행 중 중단과 롤백

```
bash demo/scene5.sh
```

1. 실행 전 상태 조회 후 Enter를 누르면 유지보수 등록 명령이 시작되고, COMMIT 전에 10초간 대기한다.
2. 화면에 "지금 Ctrl+C를 누르세요"가 나오면 **대기 중에 Ctrl+C**를 누른다. 스크립트가 같은 조회를 다시 실행한다.
3. 이어서 같은 명령을 백그라운드로 실행하고 3초 뒤 `kill -9`로 강제 종료한 뒤, 같은 조회를 한 번 더 실행한다.

확인할 결과: 실행 전, Ctrl+C 후, `kill -9` 후의 세 조회가 모두 같다(ETCH-01 상태, 1593·1595 예약 상태, `maintenance_rows`가 동일).

## 5. 시연 동영상

[시연 동영상](https://youtu.be/nO8NvxS_aJ8) · [최종 보고서](docs/SemiDB_report.pdf)

## 참고: CLI와 전체 시험

### CLI
`python src/app.py <그룹> <동작>` (`EQ_USER`, `EQ_PASSWORD` 환경변수로 로그인). 명령 목록은 `docs/app_help.txt`.

### 전체 시험 (실제 DB 사용, 끝나면 시드 상태로 복원)
```
tests/run_all.sh                          # 초기화 + 명세 시험 15건 + 정합성 점검 20건 (docs/results/ 에 로그)
.venv/bin/python tests/test_v2.py         # v2 구조 시험 97건 (끝난 뒤 tests/reset.sh)
.venv/bin/python tests/test_web.py        # 웹 시험 219건 (동시성 포함, 끝나면 reset.sh 자동 실행. --keep 이면 복원 안 함)
EQ_USERS="op_kim op_han" tests/concurrent_reserve.sh 5   # CLI 동시 예약 5건 → 성공 1·실패 4·DB 1행
psql -f sql/integrity_demo.sql   # 무결성 오류 시연: 23505, 23503, 23514
tests/reset.sh                            # 언제든 시드 상태로 복원
bash demo/scene5.sh                       # 중단·롤백 시연: 10초 대기 중에 사람이 직접 Ctrl+C를 눌러야 한다
```
서버 동시 연결은 5개 이하로 유지한다(웹은 waitress 스레드 4개, 요청마다 연결 1개). 시험 결과 로그는 `logs/`. 명세서 Test 시트의 33행은 시험 묶음별 명세 항목 수다. 기존 실행 로그 기준 명세 시험 15건, v2 하위 확인 97건(`TEST-16~22`), 웹 하위 확인 219건(`TEST-23~32`), 환경 설정 하위 확인 21건(`TEST-33`)을 구분한다.

### 제출 파일 만들기
`./make_submission.sh` → `submission/semidb_<시각>.zip`. 필수 파일(web.py, services.py, templates/, tests/test_web.py, sql/integrity_demo.sql …)이 들어갔는지, `.env`·`.pgpass`가 빠졌는지 검사하고 결과를 출력한다. 정적 파일은 `src/static/`에서 확인할 수 있다.


