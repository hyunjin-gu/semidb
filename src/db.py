"""접속, queries.sql 로더, 트랜잭션 실행기, 오류 변환."""
import os
import re
import sys
import time
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent          # 프로젝트 최상위 (이 파일은 src/에 있다)
QUERIES_PATH = ROOT / "sql" / "queries.sql"
ENV_PATH = ROOT / ".env"
# .env에서 환경변수로 넣는 키. 이미 있는 환경변수는 덮어쓰지 않는다.
# (CLI 로그인용 EQ_USER·EQ_PASSWORD 등 다른 키는 넣지 않는다 — 지금까지처럼 직접 설정)
ENV_KEYS = ("PGHOST", "PGPORT", "PGUSER", "PGPASSWORD", "PGDATABASE", "SECRET_KEY", "FLASK_SECRET_KEY", "WEB_PORT")


def _parse_env(text):
    """python-dotenv가 없을 때 쓰는 간단한 .env 파서: KEY=VALUE, # 주석, export, 따옴표."""
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip().removeprefix("export ").strip(), v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        elif " #" in v:
            v = v.split(" #", 1)[0].rstrip()
        out[k] = v
    return out


def load_env(path=ENV_PATH):
    """프로젝트 최상위 .env → os.environ (ENV_KEYS만, 이미 있으면 그대로). .env가 없으면 아무것도 하지 않는다."""
    path = Path(path)
    if not path.is_file():
        return {}
    try:
        from dotenv import dotenv_values
        values = dotenv_values(path)
    except ImportError:
        values = _parse_env(path.read_text(encoding="utf-8"))
    added = {}
    for k in ENV_KEYS:
        v = values.get(k)
        if v not in (None, "") and k not in os.environ:
            os.environ[k] = added[k] = v
    return added


load_env()


# ---------------------------------------------------------------- 오류 ----
class AppError(Exception):
    """응용 프로그램 오류의 공통 부모."""


class Conflict(AppError): pass            # 23P01, 23505
class ValidationError(AppError): pass     # 23514, 23503, 22xxx, 프로그램 검사
class PermissionError(AppError): pass     # 역할 권한 (내장 PermissionError를 가림)
class QualificationError(AppError): pass  # 자격 없음
class StateError(AppError): pass          # 조건부 UPDATE rowcount == 0
class LockError(AppError): pass           # 재시도 후에도 교착/잠금 시간 초과
class Abort(AppError): pass               # 사용자 중단(Ctrl-C)
class ConfigError(AppError): pass         # 접속 정보(PGUSER·PGDATABASE) 없음


def translate_error(e):
    """psycopg 예외를 응용 오류로 바꾼다. 해당 없으면 원본을 그대로 돌려준다."""
    code = getattr(e, "sqlstate", None) or ""
    msg = (getattr(getattr(e, "diag", None), "message_primary", None) or str(e)).strip()
    if code in ("23P01", "23505"):
        return Conflict(f"충돌: {msg}")
    if code in ("23514", "23503") or code.startswith("22"):
        return ValidationError(f"입력 오류: {msg}")
    if code == "42501":
        return PermissionError(f"권한 없음: {msg}")
    return e


# ---------------------------------------------------------- 질의 로더 ----
class Query(str):
    """%s 로 변환된 SQL. .order 는 문장에 나온 $n 의 번호 순서(0이 아닌 1 기준)."""
    order: list

    def args(self, params):
        """$n 이 순서가 바뀌거나 반복돼도 맞도록 params를 펼친다."""
        try:
            return [params[n - 1] for n in self.order]
        except IndexError:
            raise ValueError(f"매개변수 부족: 필요 {max(self.order, default=0)}개, 받은 {len(params)}개")


def _convert(sql):
    sql = sql.replace("%", "%%")                     # LIKE '%x%' 등 리터럴 % 보호
    order = []
    def sub(m):
        order.append(int(m.group(1)))
        return "%s"
    sql = re.sub(r"\$(\d+)", sub, sql)
    q = Query(sql)
    q.order = order
    return q


def load_queries(path=QUERIES_PATH):
    text = Path(path).read_text(encoding="utf-8")
    parts = re.split(r"^-- @(QRY-\d+)[^\n]*\n", text, flags=re.M)
    out = {}
    for i in range(1, len(parts), 2):
        body = parts[i + 1].strip()
        out[parts[i]] = _convert(body)
    return out


Q = load_queries()


def execute(cur, q, params=()):
    """Q[...] 질의를 실행한다: db.execute(cur, Q["QRY-06"], (code,))"""
    return cur.execute(q, q.args(params) if isinstance(q, Query) else params)


# ---------------------------------------------------------------- 접속 ----
# 접속 정보는 .env 또는 PG* 환경변수에서 읽는다. 호스트·포트만 기본값이 있다. 연결 풀 없이 요청(명령)당 연결 1개.
DB_HOST = "127.0.0.1"
DB_PORT = 5433


def conn_params():
    """접속 인자 (host, port, user, dbname). PGUSER·PGDATABASE가 없으면 무엇을 설정할지 알려 주는 ConfigError."""
    missing = [k for k in ("PGUSER", "PGDATABASE") if not os.environ.get(k)]
    if missing:
        raise ConfigError(f"DB 접속 정보가 없습니다: {', '.join(missing)}. 프로젝트 최상위 .env에 넣거나"
                          f"(.env.example 참고) 환경변수로 설정하세요. 예: {missing[0]}=<본인 아이디>")
    return {"host": os.environ.get("PGHOST") or DB_HOST, "port": os.environ.get("PGPORT") or DB_PORT,
            "user": os.environ["PGUSER"], "dbname": os.environ["PGDATABASE"]}


def pg_env():
    """psql 등 하위 프로세스용 환경변수: 지금 환경 + 접속 인자(PGHOST·PGPORT·PGUSER·PGDATABASE)."""
    p = conn_params()
    return {**os.environ, "PGHOST": str(p["host"]), "PGPORT": str(p["port"]), "PGUSER": p["user"], "PGDATABASE": p["dbname"]}


def connect():
    """접속 정보: 환경변수(PGHOST·PGPORT·PGUSER·PGDATABASE, .env에서 채워질 수 있음). 호스트·포트가 없으면 127.0.0.1:5433.
    비밀번호는 넘기지 않는다: libpq가 PGPASSWORD(있으면) 또는 ~/.pgpass를 쓴다."""
    return psycopg.connect(**conn_params(), options="-c timezone=Asia/Seoul")


# ------------------------------------------------------- 시연 옵션 도우미 ----
def demo_hold(seconds):
    """--hold N: 잠금 획득 후 COMMIT 전에 대기."""
    if seconds:
        print(f"[HOLD] {seconds}초 대기 중 (잠금 유지)…", flush=True)
        time.sleep(seconds)


def demo_fail(step, fail_at):
    """--fail-at STEP: 해당 단계 직후 예외 발생."""
    if fail_at and fail_at == step:
        raise RuntimeError(f"--fail-at {step}: 시연용 강제 오류")


# ------------------------------------------------------------ 트랜잭션 ----
RETRY_CODES = ("40P01", "55P03")


def run_transaction(conn, work, retries=3):
    """work(cur) 를 한 트랜잭션으로 실행하고 결과를 돌려준다.

    - 시작 직후 QRY-29 (lock_timeout)
    - 40P01 / 55P03 은 ROLLBACK 후 최대 retries 회 시도
    - 그 외 오류·Ctrl-C 는 ROLLBACK 후 변환/전파
    work 안에서 첫 문장은 장비 행 잠금이어야 한다(호출자 책임).
    """
    last = None
    for attempt in range(1, retries + 1):
        try:
            with conn.cursor() as cur:
                execute(cur, Q["QRY-29"])
                result = work(cur)
            conn.commit()
            return result
        except KeyboardInterrupt:
            conn.rollback()
            raise Abort("사용자 중단")
        except psycopg.Error as e:
            conn.rollback()
            if getattr(e, "sqlstate", None) in RETRY_CODES:
                last = e
                print(f"[RETRY] {e.sqlstate} 발생 — ROLLBACK 후 재시도 {attempt}/{retries}",
                      file=sys.stderr, flush=True)
                time.sleep(0.2 * attempt)
                continue
            t = translate_error(e)
            raise t from e
        except BaseException:
            conn.rollback()
            raise
    raise LockError(f"잠금 충돌로 {retries}회 시도 실패 ({last.sqlstate})") from last


# ------------------------------------------------- 입력 파싱·표 출력 도우미 ----
from datetime import datetime  # noqa: E402
import unicodedata  # noqa: E402

PAGE_SIZE = 20


def parse_dt(s, name="시각"):
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M")
    except (ValueError, TypeError):
        raise ValidationError(f"{name} 형식 오류: 'YYYY-MM-DD HH:MM' ({s!r})")


def parse_date(s, name="날짜"):
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        raise ValidationError(f"{name} 형식 오류: YYYY-MM-DD ({s!r})")


def _w(s):  # 한글 등 전각 문자는 2칸
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def print_table(headers, rows):
    """고정폭 열 표 출력. None은 '-'."""
    cells = [[("-" if v is None else str(v)) for v in r] for r in rows]
    widths = [max([_w(h)] + [_w(r[i]) for r in cells]) for i, h in enumerate(headers)]
    def line(vals):
        return "  ".join(v + " " * (w - _w(v)) for v, w in zip(vals, widths)).rstrip()
    print(line(headers))
    print("  ".join("-" * w for w in widths))
    for r in cells:
        print(line(r))
