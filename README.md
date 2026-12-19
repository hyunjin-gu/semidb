# 반도체 제조장비 예약·운영 관리 시스템 — 실행 안내

DB: PostgreSQL 16 (서버 `<서버주소>:<포트>`, DB·사용자 이름 = `<본인 아이디>`; `.env`의 PGHOST·PGPORT·PGUSER·PGDATABASE). 비밀번호는 `~/.pgpass`(chmod 600)에만 둔다.

## 1. 준비 (처음 한 번)
```
python3 -m venv .venv && .venv/bin/pip install -r src/requirements.txt
psql -h <서버주소> -p <포트> -U <본인 아이디> -d <본인 아이디> -v ON_ERROR_STOP=1 -f sql/schema.sql   # 테이블 8개 (다시 실행하면 초기화)
psql -h <서버주소> -p <포트> -U <본인 아이디> -d <본인 아이디> -v ON_ERROR_STOP=1 -f sql/seed.sql     # 시드 (예약 1,597행)
```

## 2. 웹 실행
1. `.env` 설정: `cp .env.example .env && chmod 600 .env` 후 `FLASK_SECRET_KEY`(`python3 -c "import secrets; print(secrets.token_hex(32))"`), `WEB_PORT`(빈 포트, `ss -ltn`으로 확인)를 채운다. `.env`는 Git·제출 zip에 넣지 않는다.
2. 서버에서 실행: `.venv/bin/python src/web.py` → `http://127.0.0.1:<WEB_PORT>` 에서 대기한다 (Ctrl-C로 종료).
3. 내 PC 브라우저로 보기: VS Code 하단 **"포트"(PORTS) 탭 → "포트 추가" → `WEB_PORT` 값 입력**. 전달된 주소 `http://localhost:<포트>`를 내 PC 브라우저에서 연다.
   (VS Code를 쓰지 않으면 `ssh -L <포트>:127.0.0.1:<포트> <서버>`.)
4. 화면의 Bootstrap·Chart.js는 CDN이라 브라우저에 인터넷이 필요하다(막혀도 표는 보인다).

### 역할별 테스트 계정 (비밀번호는 모두 `pass1234`)
| 역할 | 계정 | 할 수 있는 것 |
|---|---|---|
| ADMIN | `admin` | 장비 등록·수정, 예약 승인·반려, 자격 등록, 사용자 관리·비활성화, 통계 |
| ENGINEER | `eng_park`, `eng_lee`, `eng_choi` | 장비 상태 변경, 유지보수 등록·시작·완료·취소 |
| OPERATOR | `op_kim`(ETCH·CMP), `op_han`(ETCH), `op_lee`(CVD·PVD), `op_jung`(CVD), `op_kang`(CVD·PVD), `op_yoon`(CMP·ETCH), `op_song`(LITHO) | 예약 신청·취소, 가동 시작·종료. 해당 종류 자격이 있는 장비만 예약 가능 |

## 3. CLI
`python src/app.py <그룹> <동작>` (`EQ_USER`, `EQ_PASSWORD` 환경변수로 로그인). 명령 목록은 `docs/app_help.txt`.

## 4. 시험 (실제 DB 사용, 끝나면 시드 상태로 복원)
```
tests/run_all.sh                          # 초기화 + 명세 시험 15건 + 정합성 점검 20건 (docs/results/ 에 로그)
.venv/bin/python tests/test_v2.py         # v2 구조 시험 97건 (끝난 뒤 tests/reset.sh)
.venv/bin/python tests/test_web.py        # 웹 시험 87건 (동시성 포함, 끝나면 reset.sh 자동 실행. --keep 이면 복원 안 함)
EQ_USERS="op_kim op_han" tests/concurrent_reserve.sh 5   # CLI 동시 예약 5건 → 성공 1·실패 4·DB 1행
psql -h <서버주소> -p <포트> -U <본인 아이디> -d <본인 아이디> -f sql/integrity_demo.sql   # 무결성 오류 시연: 23505, 23503, 23514
tests/reset.sh                            # 언제든 시드 상태로 복원
bash demo/scene5.sh                       # 중단·롤백 시연: 10초 대기 중에 사람이 직접 Ctrl+C를 눌러야 한다
```
서버 동시 연결은 5개 이하로 유지한다(웹은 waitress 스레드 4개, 요청마다 연결 1개). 시험 결과 로그는 `logs/`.

## 5. 제출 파일 만들기
`./make_submission.sh` → `submission/semidb_<시각>.zip`. 필수 파일(web.py, services.py, templates/, tests/test_web.py, sql/integrity_demo.sql …)이 들어갔는지, `.env`·`.pgpass`가 빠졌는지 검사하고 결과를 출력한다. `static/`은 CDN을 쓰므로 현재 없다(생기면 자동 포함).
