""".env·접속 정보 읽기 시험. 사용: .venv/bin/python tests/test_env.py

각 경우를 새 프로세스에서 실행해 실제 환경변수·.env를 건드리지 않는다. 1~7은 psycopg.connect를 가짜로 바꿔 DB에 접속하지 않고,
8(데모 스크립트)은 임시 프로젝트 사본에서 시드 시연 계정으로 실제 로그인·조회만 한다(읽기 전용).
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, SRC)
results = []
PG = ("PGHOST", "PGPORT", "PGUSER", "PGPASSWORD", "PGDATABASE")


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"   -> {str(detail)[:400]}"))


# db를 불러온 뒤(실제 .env에서 읽힌 값은 지움) 임시 .env로 load_env → connect()가 넘기는 인자 또는 오류를 돌려준다.
PROBE = r"""
import json, os, sys
sys.path.insert(0, SRC)
if NO_DOTENV:
    import builtins
    real = builtins.__import__
    def fake(name, *a, **k):
        if name == "dotenv" or name.startswith("dotenv."):
            raise ImportError("dotenv 없음(시험)")
        return real(name, *a, **k)
    builtins.__import__ = fake
import db
for k in db.ENV_KEYS:
    if k not in KEEP:
        os.environ.pop(k, None)
added = db.load_env(ENV)
seen, err = {}, None
db.psycopg.connect = lambda **kw: seen.update(kw)
try:
    db.connect()
except db.ConfigError as e:
    err = str(e)
print(json.dumps({"added": sorted(added), "env": {k: os.environ.get(k) for k in db.ENV_KEYS}, "connect": seen, "error": err}))
"""


def probe(env_text=None, preset=None, no_dotenv=False):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, ".env")
        if env_text is not None:
            with open(path, "w", encoding="utf-8") as f:
                f.write(env_text)
        code = f"SRC={SRC!r}; ENV={path!r}; NO_DOTENV={no_dotenv}; KEEP={sorted(preset or {})!r}\n" + PROBE
        env = {k: v for k, v in os.environ.items() if k not in PG}
        env.update(preset or {})
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=d)
        if r.returncode:
            return {"crash": r.stderr[-400:]}
        return json.loads(r.stdout.strip().splitlines()[-1])


EXAMPLE = open(os.path.join(ROOT, ".env.example"), encoding="utf-8").read()
ME = {"PGUSER": "tester", "PGDATABASE": "testdb"}

# 1) .env도 PG* 환경변수도 없음 → 접속하지 않고 무엇을 설정할지 알려 줌 ($USER로 대신하지 않음)
r = probe(None)
check(".env·PG* 없음: PGUSER·PGDATABASE를 설정하라는 오류(접속 안 함)", r.get("added") == [] and r.get("connect") == {}
      and r.get("error") and "PGUSER" in r["error"] and "PGDATABASE" in r["error"] and ".env" in r["error"], r)

# 2) 아이디·DB 이름만 환경변수로 → 호스트·포트는 기본 127.0.0.1:5433, 비밀번호는 넘기지 않음
r = probe(None, preset=ME)
check("기본 호스트·포트 127.0.0.1:5433 + 환경변수의 아이디·DB", r["connect"].get("host") == "127.0.0.1" and str(r["connect"].get("port")) == "5433"
      and r["connect"].get("user") == "tester" and r["connect"].get("dbname") == "testdb", r)
check("접속 인자에 비밀번호가 없음(libpq가 PGPASSWORD 또는 ~/.pgpass 사용)", "password" not in r["connect"], r)

# 3) .env.example 그대로: 값이 있는 PGHOST·PGPORT만 들어가고, 빈 PGUSER·PGDATABASE 때문에 오류
r = probe(EXAMPLE)
check(".env.example: 값이 있는 PGHOST·PGPORT만 들어감(빈 값은 무시)", r.get("added") == ["PGHOST", "PGPORT"], r)
check(".env.example 그대로면 아이디·DB를 채우라는 오류", r.get("error") and "PGUSER" in r["error"], r)
check(".env.example에 실제 서버 주소·비밀번호·비밀키 값이 없음", all(l.split("=", 1)[1].strip() in ("", "127.0.0.1", "5433")
      for l in EXAMPLE.splitlines() if "=" in l and not l.startswith("#")), EXAMPLE)

# 4) .env 값으로 접속, 이미 있는 환경변수가 우선
r = probe(EXAMPLE + "PGUSER=envuser\nPGDATABASE=envdb\n", preset={"PGHOST": "db.example.invalid", "PGPASSWORD": "from-env"})
check("이미 있는 환경변수 우선(PGHOST·PGPASSWORD 그대로), 나머지는 .env", r["env"]["PGHOST"] == "db.example.invalid" and r["env"]["PGPASSWORD"] == "from-env"
      and "PGHOST" not in r["added"] and r["connect"]["host"] == "db.example.invalid" and r["connect"]["user"] == "envuser"
      and r["connect"]["dbname"] == "envdb" and str(r["connect"]["port"]) == "5433", r)

# 5) python-dotenv가 없을 때 간단한 파서: 주석·export·따옴표·빈 값·목록에 없는 키
TRICKY = """# 주석
export PGHOST=10.0.0.9
PGPORT = "6543"
PGUSER='user one'
PGDATABASE=dbx   # 줄 끝 주석
PGPASSWORD=
SECRET_KEY=abc=def
EQ_PASSWORD=should-not-load
"""
r = probe(TRICKY, no_dotenv=True)
check("dotenv 없음 → 간단 파서: export·따옴표·줄끝 주석·'=' 포함 값", r["env"]["PGHOST"] == "10.0.0.9" and r["env"]["PGPORT"] == "6543"
      and r["env"]["PGUSER"] == "user one" and r["env"]["PGDATABASE"] == "dbx" and r["env"]["SECRET_KEY"] == "abc=def", r)
check("빈 PGPASSWORD는 넣지 않음(→ ~/.pgpass)", r["env"]["PGPASSWORD"] is None and "PGPASSWORD" not in r["added"], r)
check("목록에 없는 키(EQ_PASSWORD)는 넣지 않음", "EQ_PASSWORD" not in r["added"], r)
r2 = probe(TRICKY)
check("python-dotenv와 간단 파서 결과가 같음", r2["env"] == r["env"], (r2.get("env"), r.get("env")))

# 6) 셸 스크립트용 tests/pg_env.sh: .env 없으면 기본 호스트·포트 + 설정 안내로 실패, PG* 환경변수가 있으면 통과
with tempfile.TemporaryDirectory() as d:
    os.makedirs(os.path.join(d, "tests"))
    with open(os.path.join(ROOT, "tests", "pg_env.sh"), encoding="utf-8") as f, open(os.path.join(d, "tests", "pg_env.sh"), "w", encoding="utf-8") as g:
        g.write(f.read())
    env = {k: v for k, v in os.environ.items() if k not in PG}
    sh = f'source "{d}/tests/pg_env.sh"; echo "rc=$? $PGHOST:$PGPORT:${{PGUSER:-}}"'
    a = subprocess.run(["bash", "-c", sh], capture_output=True, text=True, env=env)
    b = subprocess.run(["bash", "-c", sh], capture_output=True, text=True, env={**env, **ME})
    with open(os.path.join(d, ".env"), "w", encoding="utf-8") as f:
        f.write('PGHOST=10.1.2.3\nexport PGPORT="6000"\nPGUSER=fileuser\nPGDATABASE=filedb\nSECRET_KEY=x\n')
    c = subprocess.run(["bash", "-c", sh + '; echo "$PGDATABASE ${SECRET_KEY:-없음}"'], capture_output=True, text=True, env=env)
check("pg_env.sh: .env·PG* 없음 → 127.0.0.1:5433 + 설정 안내 후 실패", "rc=1 127.0.0.1:5433:" in a.stdout and "PGUSER" in a.stderr, (a.stdout, a.stderr))
check("pg_env.sh: PG* 환경변수로 통과", "rc=0 127.0.0.1:5433:tester" in b.stdout, b.stdout)
check("pg_env.sh: .env의 PG*만 읽음(따옴표·export 처리, 다른 키는 안 읽음)", "rc=0 10.1.2.3:6000:fileuser" in c.stdout and "filedb 없음" in c.stdout, c.stdout)


# 7) 웹 비밀키: SECRET_KEY 사용, 예시 값 change_me면 시작 거부
def web_start(secret):
    env = {k: v for k, v in os.environ.items() if k not in ("SECRET_KEY", "FLASK_SECRET_KEY")}
    env.update({"SECRET_KEY": secret})          # 환경변수가 .env보다 우선하므로 실제 .env와 섞이지 않는다
    code = f"import sys, os; sys.path.insert(0, {SRC!r})\nimport web; print('KEY', web.app.secret_key == os.environ.get('SECRET_KEY'))"
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)


r = web_start("test-secret-123")
check("웹: SECRET_KEY 환경변수(.env와 같은 경로)로 시작", r.returncode == 0 and "KEY True" in r.stdout, r.stderr[-300:])
r = web_start("change_me")
check("웹: SECRET_KEY가 예시 값(change_me)이면 시작 거부", r.returncode != 0 and "change_me" in (r.stderr + r.stdout), r.stderr[-300:])

# 8) 데모 스크립트(demo/_lib.sh): .env의 EQ_PASSWORD 읽기 — 이미 설정된 환경변수는 덮지 않고, .env의 빈 값도 덮지 않는다
DEMO_PW = "pass1234"                      # 시드 시연 계정 비밀번호 (README·seed.sql에 공개된 값, DB 비밀번호 아님)
sys.path.insert(0, SRC)
import db  # noqa: E402
real_pg = {k: v for k, v in db._parse_env(open(db.ENV_PATH, encoding="utf-8").read()).items()
           if k in ("PGHOST", "PGPORT", "PGUSER", "PGDATABASE", "PGPASSWORD")} if db.ENV_PATH.is_file() else {}
real_pg = {**real_pg, **{k: os.environ[k] for k in PG if os.environ.get(k)}}   # 이 시험을 실행한 환경의 접속 정보


def demo_login(env_lines, extra_env=None, cmd='EQ_USER=op_kim app equip list --type ETCH'):
    """임시 프로젝트 사본(.env만 다름)에서 demo/_lib.sh를 불러 시연 계정으로 로그인·조회."""
    with tempfile.TemporaryDirectory() as d:
        for sub in ("demo", "tests"):
            os.makedirs(os.path.join(d, sub))
        for rel in ("demo/_lib.sh", "tests/pg_env.sh"):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f, open(os.path.join(d, rel), "w", encoding="utf-8") as g:
                g.write(f.read())
        os.symlink(os.path.join(ROOT, ".venv"), os.path.join(d, ".venv"))
        os.symlink(SRC, os.path.join(d, "src"))
        with open(os.path.join(d, ".env"), "w", encoding="utf-8") as f:
            f.write("".join(f"{k}={v}\n" for k, v in real_pg.items()) + env_lines)
        # 이 시험 프로세스가 실제 .env에서 읽어 둔 값(WEB_PORT 등)이 임시 .env보다 우선하지 않게 뺀다
        env = {k: v for k, v in os.environ.items() if k not in PG + ("EQ_USER", "EQ_PASSWORD", "PGOPTIONS", "WEB_PORT", "SECRET_KEY", "FLASK_SECRET_KEY")}
        env.update(extra_env or {})
        r = subprocess.run(["bash", "-c", f'source "{d}/demo/_lib.sh" && {cmd}'], capture_output=True, text=True, env=env, timeout=60)
        ok = r.returncode == 0 and "총 " in r.stdout
        return ok, r.stdout + r.stderr


ok, out = demo_login(f"EQ_PASSWORD={DEMO_PW}\n")
check("데모 ①: .env에 EQ_PASSWORD, 명령줄에 없음 → 로그인 성공", ok, "실패" if not ok else "")
ok, out = demo_login("EQ_USER=\nEQ_PASSWORD=\n", {"EQ_PASSWORD": DEMO_PW})
check("데모 ②: .env의 EQ_PASSWORD가 비어 있고 명령줄로 줌 → 로그인 성공(빈 값이 덮지 않음)", ok, "실패" if not ok else "")
ok, out = demo_login("EQ_USER=\nEQ_PASSWORD=\n")
check("데모 ③: 둘 다 없음 → 로그인 시도 없이 무엇을 설정할지 안내", not ok and "EQ_PASSWORD" in out and ".env" in out and "로그인 실패" not in out,
      "안내 없음" if ok else "")
ok, out = demo_login(f"EQ_PASSWORD={DEMO_PW}\n", {"EQ_PASSWORD": "wrong-password-for-test"})
check("데모 ④: 이미 설정된 환경변수가 .env보다 우선(틀린 값을 주면 로그인 실패)", not ok and "로그인 실패" in out, "성공함" if ok else "")
ok, out = demo_login('PGOPTIONS="-c timezone=Asia/Seoul"\nWEB_PORT=15999   # 줄 끝 주석\n',
                     cmd='[ "$PGOPTIONS" = "-c timezone=Asia/Seoul" ] && [ "$WEB_PORT" = "15999" ] && echo "총 OK"')
check("데모 ⑤: 따옴표 값·줄 끝 주석도 source와 같게 읽음", ok, "다름" if not ok else "")

print(f"\n합계 {len(results)}건: 통과 {sum(results)}, 실패 {len(results) - sum(results)}")
sys.exit(0 if all(results) else 1)
