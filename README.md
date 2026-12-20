# 반도체 제조장비 예약·운영 관리 시스템 — 실행 안내

## 1. 주제와 주요 기능

SemiDB는 여러 연구실이 고가의 반도체 장비를 함께 쓰는 대학 공동기기센터의 내부 운영 환경에서, 예약과 점검 일정이 몰릴 때마다 반복되던 중복 예약·점검 중 오승인·자격 미달 사용 위험을 없애기 위한 장비 예약·운영 관리 시스템입니다.
지금까지 엑셀 예약표, 메일, 교육 이수 명단을 사람이 눈으로 대조해 왔다면, 조금만 바빠도 같은 실수가 다시 생길 수밖에 없습니다. SemiDB는 한 장비군부터 기존 엑셀 명단을 지원 양식에 맞춰 올려 부담 없이 시작할 수 있고, 기관 자체 서버에서 운영해 외부로 데이터가 새지 않습니다. 동시 신청은 자동으로 막아 1건만 접수하고 수리·점검과 겹치는 대기 예약은 자동 정리해, 담당자는 최종 승인 판단에만 집중할 수 있습니다.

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


시연 스크립트는 초기화를 포함할 수 있으므로 제출용 실습 DB에서만 실행한다. 프로젝트 루트에서 가상환경을 활성화하고 `.env`와 시연 계정을 기존 스크립트 안내대로 설정한다.

| 상황 | 실행 절차 | 확인할 결과 |
|---|---|---|
| 정상 | `bash demo/scene2.sh` | 마지막 psql 조회에서 예약 `COMPLETED`, 장비 `IDLE`, 가동 기록 확인 |
| 잘못된 입력 | `bash demo/scene3.sh` | 직접 변경 시 제약 위반과 최종 조회 확인 |
| 동시 요청 | `demo/scene4_commands.txt`의 공통 준비를 A/B 두 터미널에서 적용하고 초기화는 한 번만 수행한 뒤, 4-1의 A/B 명령을 표시된 터미널에서 순서대로 실행, 마지막 목록 조회 | 같은 시간대에 대기·승인 예약 1행 |
| 실행 중 중단 | `bash demo/scene5.sh`의 대기 중 Ctrl+C | 마지막 전후 상태 조회를 비교해 변경이 남지 않았는지 확인. 영상 장면 5는 강제 종료 후 별도 조회한 결과로, Ctrl+C 절차와 종료 방식이 다르다 |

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


