"""명세서 TEST-01 ~ TEST-15 를 실제로 실행하고 결과를 JSON 으로 저장한다.

  .venv/bin/python tests/run_spec_tests.py [결과.json]

* 각 테스트 앞에서 schema.sql + seed.sql 로 DB를 초기화한다(내 DB의 앱 테이블 8개만 대상, lab_note 는 건드리지 않음).
* 동시성·중단 테스트는 터미널 두 개 대신 subprocess 로 두 프로세스를 띄워 같은 상황을 만든다.
* TEST-15 는 DBeaver 수동 실험(sql/deadlock_demo.sql) 대신 psycopg 연결 두 개로 같은 절차를 자동 실행한다.
"""
import contextlib
import io
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
import psycopg  # noqa: E402

import db  # noqa: E402

KST = ZoneInfo("Asia/Seoul")
os.environ.update(db.pg_env())            # psql·하위 프로세스도 .env / PG* 접속 정보를 쓴다
PSQL = ["psql", "-X", "-v", "ON_ERROR_STOP=1", "-q"]
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "tests", "spec_results.json")
results = {}


def reset():
    for f in ("sql/schema.sql", "sql/seed.sql"):
        p = subprocess.run(PSQL + ["-f", os.path.join(ROOT, f)], capture_output=True, text=True)
        if p.returncode:
            raise SystemExit(f"초기화 실패: {f}\n{p.stderr}")


def env_for(user):
    return dict(os.environ, EQ_USER=user, EQ_PASSWORD=os.environ.get("EQ_PASSWORD_OVERRIDE", "pass1234"))


def cli(user, *args, password=None):
    e = env_for(user)
    if password:
        e["EQ_PASSWORD"] = password
    p = subprocess.run([sys.executable, os.path.join(ROOT, "src", "app.py"), *args], env=e, capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr).strip()


def popen(user, *args):
    return subprocess.Popen([sys.executable, os.path.join(ROOT, "src", "app.py"), *args], env=env_for(user),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def q(sql, p=()):
    with db.connect() as c:
        cur = c.cursor()
        cur.execute(sql, p)
        return cur.fetchall()


def rec(tid, ok, actual, note=None):
    results[tid] = {"ok": bool(ok), "actual": actual, "note": note}
    print(f"{'통과' if ok else '실패'}  {tid}  {actual}")


def rid_of(out):
    return int(out.split("#")[1].split()[0])


now = datetime.now(KST)
DAY = (now + timedelta(days=7)).strftime("%Y-%m-%d")
fmt = lambda d: d.strftime("%Y-%m-%d %H:%M")  # noqa: E731
soon = (now + timedelta(minutes=10)).replace(second=0, microsecond=0, tzinfo=None)
# 시드의 12-21 예약(#1593, #1595; 마지막은 17:00 종료)까지 덮는 유지보수 시간. 시연일(12-18 15:00)에는 72시간.
_cover = datetime(2026, 12, 21, 17, 0, tzinfo=KST) - now
HOURS = str(max(72, int(_cover.total_seconds() // 3600) + 2))


def etch01_state():
    return (q("SELECT status FROM equipment WHERE equipment_code='ETCH-01'")[0][0],
            q("SELECT count(*) FROM maintenance WHERE equipment_id=1 AND status='IN_PROGRESS'")[0][0],
            q("SELECT status FROM reservation WHERE reservation_id=1593")[0][0],
            q("SELECT status FROM reservation WHERE reservation_id=1595")[0][0],
            q("SELECT count(*) FROM equipment_status_history WHERE equipment_id=1")[0][0],
            q("SELECT count(*) FROM maintenance")[0][0])


# ---------------------------------------------------------------- TEST-01
def t01():
    reset()
    rc, o = cli("op_kim", "equip", "available", "--from", fmt(soon), "--to", fmt(soon + timedelta(hours=4)), "--type", "ETCH")
    avail = "ETCH-02" in o
    rc, o = cli("op_kim", "reserve", "create", "ETCH-02", "--from", fmt(soon), "--to", fmt(soon + timedelta(hours=4)), "--purpose", "TEST-01")
    rid = rid_of(o)
    r = [cli("admin", "reserve", "approve", str(rid)), cli("op_kim", "op", "start", str(rid)),
         cli("op_kim", "op", "end", str(rid), "--wafers", "25"), cli("op_kim", "op", "history", "--mine", "--limit", "3")]
    first = [l for l in r[3][1].splitlines() if "ETCH-02" in l][:1]
    st = q("SELECT status FROM reservation WHERE reservation_id=%s", (rid,))[0][0]
    op = q("SELECT wafer_count, result FROM operation_log WHERE reservation_id=%s", (rid,))
    eq = q("SELECT status FROM equipment WHERE equipment_code='ETCH-02'")[0][0]
    h = q("SELECT old_status, new_status FROM equipment_status_history h JOIN equipment e USING (equipment_id) "
          "WHERE e.equipment_code='ETCH-02' AND h.reason LIKE %s ORDER BY history_id", (f"%예약 #{rid}%",))
    top = q("SELECT r.reservation_id FROM operation_log o JOIN reservation r USING (reservation_id) ORDER BY o.started_at DESC LIMIT 1")[0][0]
    ok = (avail and all(x[0] == 0 for x in r) and st == "COMPLETED" and op == [(25, "NORMAL")] and eq == "IDLE"
          and h == [("IDLE", "RUNNING"), ("RUNNING", "IDLE")] and top == rid and first)
    rec("TEST-01", ok, f"예약 #{rid} {st}, 가동 기록 wafer_count/result={op}, ETCH-02 {eq}, 상태 이력 {h}, "
                       f"op history 맨 위 가동 예약 #{top}, available에 ETCH-02 {'포함' if avail else '없음'}")


# ---------------------------------------------------------------- TEST-02
def t02():
    reset()
    a = popen("op_kim", "reserve", "create", "ETCH-03", "--from", f"{DAY} 09:00", "--to", f"{DAY} 12:00", "--purpose", "TEST-02 A", "--hold", "5")
    time.sleep(1.0)
    t0 = time.time()
    rcb, ob = cli("op_han", "reserve", "create", "ETCH-03", "--from", f"{DAY} 10:00", "--to", f"{DAY} 11:00", "--purpose", "TEST-02 B")
    waited = time.time() - t0
    oa = a.communicate()[0]
    n = q("SELECT count(*) FROM reservation r JOIN equipment e USING (equipment_id) WHERE e.equipment_code='ETCH-03' "
          "AND r.status IN ('PENDING','APPROVED') AND r.start_at >= %s::timestamptz", (f"{DAY} 00:00+09",))[0][0]
    ok = a.returncode == 0 and rcb != 0 and "겹칩니다" in ob and n == 1
    rec("TEST-02", ok, f"A 종료코드 {a.returncode}({'성공' if a.returncode == 0 else '실패'}), B 종료코드 {rcb}, B 대기 약 {waited:.1f}초, "
                       f"B 메시지: {ob.splitlines()[-1][:80]}, 해당 시간대 대기·승인 예약 {n}건")


# ---------------------------------------------------------------- TEST-03
def t03():
    reset()
    with db.connect() as c:
        cur = c.cursor()
        ins = ("INSERT INTO reservation (equipment_id, user_id, start_at, end_at, purpose) "
               "SELECT equipment_id, 5, %s::timestamptz, %s::timestamptz, 'TEST-03' FROM equipment WHERE equipment_code='ETCH-03'")
        cur.execute(ins, ("2030-01-01 09:00+09", "2030-01-01 12:00+09"))
        try:
            cur.execute(ins, ("2030-01-01 10:00+09", "2030-01-01 11:00+09"))
            code, name = None, None
        except psycopg.Error as e:
            code, name = e.sqlstate, e.diag.constraint_name
        c.rollback()
    n = q("SELECT count(*) FROM reservation WHERE purpose='TEST-03'")[0][0]
    rec("TEST-03", code == "23P01" and name == "ex_reservation_no_overlap" and n == 0,
        f"두 번째 INSERT → SQLSTATE {code}, 제약 {name}. ROLLBACK 후 TEST-03 행 {n}건")


# ---------------------------------------------------------------- TEST-04
def t04():
    reset()
    p = subprocess.run(["bash", os.path.join(ROOT, "tests", "concurrent_reserve.sh"), "10"], capture_output=True, text=True,
                       env=dict(os.environ, CODE="ETCH-03", DAYS_AHEAD="30"), timeout=240)
    out = p.stdout + p.stderr
    m = re.search(r"성공 (\d+), 실패 (\d+), DB에 저장된 행 (\d+)", out)
    dead = re.search(r"40P01|deadlock|교착", out, re.I)
    ok = bool(m) and m.groups() == ("1", "9", "1") and not dead and p.returncode == 0
    rec("TEST-04", ok, f"CODE=ETCH-03 tests/concurrent_reserve.sh 10 → {m.group(0) if m else out[-120:]}, 교착 관련 로그 {'있음' if dead else '없음'}, "
                       f"종료코드 {p.returncode}")


# ---------------------------------------------------------------- TEST-05
def t05():
    reset()
    a = popen("eng_park", "maint", "start", "ETCH-01", "--type", "REPAIR", "--hours", HOURS, "--desc", "TEST-05 동시성", "--hold", "5")
    time.sleep(1.2)
    rcb, ob = cli("admin", "reserve", "approve", "1595")
    oa = a.communicate()[0]
    mid = q("SELECT max(maintenance_id) FROM maintenance")[0][0]
    rs = q("SELECT reservation_id, status, cancelled_by_maintenance_id, cancel_reason FROM reservation WHERE reservation_id IN (1593,1595) ORDER BY 1")
    eq = q("SELECT status FROM equipment WHERE equipment_code='ETCH-01'")[0][0]
    ok = (a.returncode == 0 and rcb != 0 and mid == 38 and all(r[1] == "CANCELLED" and r[2] == 38 and r[3] for r in rs) and eq == "MAINTENANCE")
    rec("TEST-05", ok, f"maint start --hours {HOURS}(12-21 예약까지 덮도록 계산) → 유지보수 #{mid} 생성, 예약 {[(r[0], r[1], r[2]) for r in rs]}(상태, 원인 유지보수 FK), 승인 요청 종료코드 {rcb} "
                       f"→ {ob.splitlines()[-1][:70]}, ETCH-01 {eq}")


# ------------------------------------------------------------ TEST-06/07
def interrupted(sig):
    reset()
    base = etch01_state()
    p = popen("eng_park", "maint", "start", "ETCH-01", "--type", "REPAIR", "--hours", HOURS, "--desc", "중단 테스트", "--hold", "10")
    lines = []
    for line in p.stdout:                       # [HOLD] 가 보일 때까지 = 모든 변경을 실행하고 COMMIT 전 대기 중
        lines.append(line.rstrip())
        if "[HOLD]" in line:
            break
    during = etch01_state()                      # 다른 세션에서 본 대기 중 상태(커밋 전 데이터 비공개)
    p.send_signal(sig)
    rest = p.communicate()[0]
    t0 = time.time()
    free = False
    while time.time() - t0 < 10:                 # 서버가 세션 종료를 감지해 장비 행 잠금을 푸는지
        try:
            with db.connect() as c:
                c.execute("SET lock_timeout='1s'")
                c.execute("SELECT 1 FROM equipment WHERE equipment_code='ETCH-01' FOR UPDATE NOWAIT")
                free = True
                break
        except psycopg.Error:
            time.sleep(0.5)
    return base, during, etch01_state(), p.returncode, lines + rest.splitlines(), free, round(time.time() - t0, 1)


def t06():
    base, during, after, rc, out, free, _ = interrupted(signal.SIGINT)
    abort = any("[ABORT]" in l for l in out)
    rec("TEST-06", rc == 130 and abort and during == base and after == base and free,
        f"maint start --hours {HOURS} --hold 10 중 SIGINT(Ctrl+C) → 종료코드 {rc}, [ABORT] 메시지 {'출력' if abort else '없음'}. 대기 중 다른 세션에서 본 상태=실행 전과 동일({during == base}), "
        f"중단 후 (장비 상태, 진행 중 유지보수, #1593, #1595, 상태 이력 수, 유지보수 수)={after}, 장비 행 잠금 해제 {free}")


def t07():
    base, during, after, rc, out, free, waited = interrupted(signal.SIGKILL)
    rec("TEST-07", rc == -9 and after == base and free,
        f"maint start --hours {HOURS} --hold 10 중 SIGKILL(kill -9) → 종료코드 {rc}(신호 9). 중단 후 상태={after}(실행 전과 동일: {after == base}), 서버가 세션을 정리해 장비 행 잠금 해제 {free}({waited}초 내)")


# ---------------------------------------------------------------- TEST-08
def t08():
    reset()
    base = etch01_state()
    rc1, o1 = cli("eng_park", "maint", "start", "ETCH-01", "--type", "REPAIR", "--hours", HOURS, "--desc", "오류 주입", "--fail-at", "cancel")
    after = etch01_state()
    rc2, o2 = cli("eng_park", "maint", "start", "ETCH-01", "--type", "REPAIR", "--hours", HOURS, "--desc", "오류 주입", "--fail-at", "after_cancel")
    after2 = etch01_state()
    ok = rc1 == 1 and "ROLLBACK" in o1 and after == base and rc2 == 2 and "유효한 단계" in o2 and after2 == base
    rec("TEST-08", ok, f"maint start --hours {HOURS} --fail-at cancel → 종료코드 {rc1}, `{o1.splitlines()[-1][:60]}…`, 상태 변화 없음({after == base}). "
                       f"--fail-at after_cancel → 종료코드 {rc2}, 실행 전에 거부(`{o2[:40]}…`), 상태 변화 없음({after2 == base})")


# ---------------------------------------------------------------- TEST-09
def t09():
    reset()
    yesterday = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    n0 = q("SELECT count(*) FROM reservation")[0][0]
    cases = [("역순 시간", ["CVD-01", "--from", f"{DAY} 15:00", "--to", f"{DAY} 12:00"], "늦어야"),
             ("12시간 초과", ["CVD-01", "--from", f"{DAY} 00:00", "--to", f"{DAY} 13:00"], "12시간"),
             ("없는 장비", ["CVD-99", "--from", f"{DAY} 09:00", "--to", f"{DAY} 11:00"], "없는 장비"),
             ("과거 시각", ["CVD-01", "--from", f"{yesterday} 09:00", "--to", f"{yesterday} 11:00"], "현재 이후")]
    got, ok = [], True
    for name, a, key in cases:
        rc, o = cli("op_lee", "reserve", "create", *a, "--purpose", "TEST-09")
        ok &= rc == 1 and key in o and "ROLLBACK" in o
        got.append(f"{name}: {o.splitlines()[-1][:50]}")
    n1 = q("SELECT count(*) FROM reservation")[0][0]
    names = []
    with db.connect() as c:                       # 프로그램 검사를 우회한 직접 INSERT → DB 제약이 거부
        for s, e in (("2030-02-01 15:00+09", "2030-02-01 12:00+09"), ("2030-02-02 00:00+09", "2030-02-02 13:00+09")):
            try:
                c.execute("INSERT INTO reservation (equipment_id, user_id, start_at, end_at, purpose) VALUES (4, 6, %s::timestamptz, %s::timestamptz, 'TEST-09')", (s, e))
                names.append(None)
            except psycopg.Error as err:
                names.append(err.diag.constraint_name)
                c.rollback()
    ok &= n0 == n1 and names == ["ck_reservation_time", "ck_reservation_max_duration"]
    rec("TEST-09", ok, f"프로그램 검사 4건 모두 [ERROR]·ROLLBACK({'; '.join(got)}). 예약 행 수 {n0}→{n1}. 직접 INSERT는 DB 제약이 거부: {names}")


# ---------------------------------------------------------------- TEST-10
def t10():
    reset()
    rc1, o1 = cli("op_lee", "reserve", "create", "PVD-02", "--from", "2026-12-23 09:00", "--to", "2026-12-23 11:00", "--purpose", "TEST-10")
    rc2, o2 = cli("op_lee", "reserve", "create", "CVD-02", "--from", "2026-12-23 09:00", "--to", "2026-12-23 11:00", "--purpose", "TEST-10")
    rc3, o3 = cli("op_lee", "equip", "available", "--from", "2026-12-23 09:00", "--to", "2026-12-23 11:00")
    ok = rc1 == 1 and "DOWN" in o1 and rc2 == 1 and "유지보수 #37" in o2 and "PVD-02" not in o3 and "CVD-02" not in o3
    rec("TEST-10", ok, f"PVD-02 → `{o1.splitlines()[-1][:55]}`, CVD-02 → `{o2.splitlines()[-1][:60]}`, equip available 결과에 PVD-02·CVD-02 "
                       f"{'없음' if ok else '있음'}({o3.splitlines()[-1]})")


# ---------------------------------------------------------------- TEST-11
def t11():
    reset()
    snap = lambda: (q("SELECT status, count(*) FROM reservation GROUP BY 1 ORDER BY 1"), q("SELECT count(*) FROM app_user")[0][0])  # noqa: E731
    s0 = snap()
    rc1, o1 = cli("op_kim", "reserve", "approve", "1595")
    rc2, o2 = cli("op_kim", "equip", "list", password="틀린비밀번호")
    rc3, o3 = cli("op_kim", "equip", "list", "--keyword", "x' OR '1'='1")
    ok = rc1 == 1 and "권한 없음" in o1 and rc2 == 1 and "로그인 실패" in o2 and "총 0건" in o3 and snap() == s0
    rec("TEST-11", ok, f"op_kim reserve approve → `{o1[:50]}…`, 틀린 비밀번호 → `{o2[:40]}…`, 인젝션 문자열 검색 → `{o3.splitlines()[-1]}`, 예약 상태별 건수·사용자 수 변화 없음({snap() == s0})")


# ---------------------------------------------------------------- TEST-12
def scans(block):
    found = re.findall(r"(Seq Scan on \w+|Bitmap Index Scan on \w+|(?:Index Only|Index) Scan(?: Backward)? using \w+)", block)
    return ", ".join(dict.fromkeys(found)) or "?"


def t12():
    reset()
    rc1, o1 = cli("admin", "stats", "usage", "--from", "2026-11-01", "--to", "2026-11-23")
    rc2, o2 = cli("admin", "stats", "monthly", "--from", "2026-09-01", "--to", "2026-11-23")
    row = [re.split(r"\s{2,}", l.strip()) for l in o1.splitlines() if l.startswith("ETCH-01")][0]
    run_h, util = float(row[4]), float(row[6])
    expect_util = round(run_h / (23 * 24) * 100, 1)           # 11-01 ~ 11-23 = 23일 = 552시간
    stats_ok = rc1 == 0 and "12대" in o1 and rc2 == 0 and abs(util - expect_util) <= 0.15
    subprocess.run(PSQL + ["-f", os.path.join(ROOT, "tests", "seed_perf.sql")], capture_output=True, text=True, check=True)
    p = subprocess.run(PSQL + ["-f", os.path.join(ROOT, "tests", "explain_compare.sql")], capture_output=True, text=True)
    subprocess.run(PSQL + ["-v", "cleanup=1", "-f", os.path.join(ROOT, "tests", "seed_perf.sql")], capture_output=True, text=True, check=True)
    cases = re.split(r"^######## ", p.stdout, flags=re.M)[1:]
    summary = []
    for c in cases:
        title = c.splitlines()[0].split("  ")[0][:28]
        parts = re.split(r"^---- ", c, flags=re.M)[1:]
        if len(parts) < 2:
            continue
        t = [re.search(r"Execution Time: ([\d.]+) ms", x) for x in parts[:2]]
        summary.append(f"{title}: 전 [{scans(parts[0])}] {t[0].group(1) if t[0] else '?'}ms → 후 [{scans(parts[1])}] {t[1].group(1) if t[1] else '?'}ms")
    n_perf = q("SELECT count(*) FROM reservation WHERE purpose='PERF'")[0][0]
    rec("TEST-12", stats_ok and p.returncode == 0 and bool(summary) and n_perf == 0,
        f"stats usage {o1.splitlines()[-1]}, ETCH-01 가동 {run_h}h → 가동률 {util}%(검산 {expect_util}%), stats monthly 종료코드 {rc2}. "
        f"seed_perf(10만 행) 후 explain_compare: " + " | ".join(summary) + f". PERF 행 정리 후 {n_perf}건",
        note=p.stdout[-3000:])


# ---------------------------------------------------------------- TEST-13
def t13():
    reset()
    n0 = q("SELECT count(*) FROM reservation")[0][0]
    rc1, o1 = cli("op_jung", "reserve", "create", "PVD-01", "--from", f"{DAY} 09:00", "--to", f"{DAY} 11:00", "--purpose", "TEST-13")
    rc2, o2 = cli("op_cho", "reserve", "create", "LITHO-02", "--from", f"{DAY} 09:00", "--to", f"{DAY} 11:00", "--purpose", "TEST-13")
    n1 = q("SELECT count(*) FROM reservation")[0][0]
    rc3, o3 = cli("admin", "qual", "grant", "op_cho", "LITHO", "--from", "2026-12-18", "--to", "2028-12-17")
    rc4, o4 = cli("op_cho", "reserve", "create", "LITHO-02", "--from", f"{DAY} 09:00", "--to", f"{DAY} 11:00", "--purpose", "TEST-13")
    rc5, o5 = cli("admin", "qual", "grant", "op_cho", "LITHO", "--from", "2030-01-02", "--to", "2030-01-01")
    with db.connect() as c:
        try:
            c.execute("INSERT INTO operator_qualification VALUES (6, 'PVD', '2030-01-02', '2030-01-01', 1)")
            name = None
        except psycopg.Error as e:
            name = e.diag.constraint_name
    n2 = q("SELECT count(*) FROM reservation")[0][0]
    ok = (rc1 == 1 and "자격" in o1 and rc2 == 1 and "자격" in o2 and n0 == n1 and rc3 == 0 and rc4 == 0 and "PENDING" in o4
          and n2 == n1 + 1 and rc5 == 1 and name == "ck_qualification_period")
    rec("TEST-13", ok, f"자격 없음(op_jung) `{o1.splitlines()[-1][:50]}…`, 만료(op_cho) `{o2.splitlines()[-1][:50]}…`(예약 행 수 {n0}→{n1}). "
                       f"갱신 후 예약 `{o4.splitlines()[-1][:50]}`(+1건). 역순 기간 CLI `{o5.splitlines()[-1][:40]}…`, 직접 INSERT 제약 {name}")


# ---------------------------------------------------------------- TEST-14
def t14():
    reset()
    a = popen("admin", "qual", "grant", "op_jung", "PVD", "--from", "2026-12-18", "--to", "2028-12-17", "--hold", "5")
    time.sleep(1.0)
    t0 = time.time()
    rcb, ob = cli("admin", "qual", "grant", "op_jung", "PVD", "--from", "2026-12-18", "--to", "2028-12-31")
    waited = time.time() - t0
    a.communicate()
    rows = q("SELECT q.expires_at::text FROM operator_qualification q JOIN app_user u USING (user_id) WHERE u.login_id='op_jung' AND q.type_code='PVD'")
    ok = a.returncode == 0 and rcb == 0 and rows == [("2028-12-31",)]
    rec("TEST-14", ok, f"두 요청 종료코드 {a.returncode}, {rcb}(B 대기 약 {waited:.1f}초). (op_jung, PVD) {len(rows)}행, 만료일 {rows[0][0] if rows else None}(나중에 커밋한 B의 값)")


# ---------------------------------------------------------------- TEST-15
def lock_pair(first, second, name, out, delay=1.0):
    c = db.connect()
    cur = c.cursor()
    t0 = time.time()
    try:
        cur.execute("SELECT 1 FROM equipment WHERE equipment_code=%s FOR UPDATE", (first,))
        time.sleep(delay)
        cur.execute("SELECT 1 FROM equipment WHERE equipment_code=%s FOR UPDATE", (second,))
        c.commit()
        out[name] = ("COMMIT", None, round(time.time() - t0, 1))
    except psycopg.Error as e:
        c.rollback()
        out[name] = ("ROLLBACK", e.sqlstate, round(time.time() - t0, 1))
    finally:
        c.close()


def run_pair(order_a, order_b):
    out = {}
    ts = [threading.Thread(target=lock_pair, args=(*order_a, "A", out)), threading.Thread(target=lock_pair, args=(*order_b, "B", out))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return out


def t15():
    reset()
    r1 = run_pair(("ETCH-01", "ETCH-02"), ("ETCH-02", "ETCH-01"))
    victims = [k for k, v in r1.items() if v[1] == "40P01"]
    committed = [k for k, v in r1.items() if v[0] == "COMMIT"]
    o1 = len(victims) == 1 and len(committed) == 1
    # ② 실패한 세션의 트랜잭션을 다시 실행
    redo = {}
    if victims:
        order = ("ETCH-01", "ETCH-02") if victims[0] == "A" else ("ETCH-02", "ETCH-01")
        lock_pair(*order, "R", redo, delay=0.2)
    o2 = redo.get("R", ("-",))[0] == "COMMIT"
    # ③ 둘 다 ETCH-01 → ETCH-02 순서
    r3 = run_pair(("ETCH-01", "ETCH-02"), ("ETCH-01", "ETCH-02"))
    o3 = all(v[0] == "COMMIT" for v in r3.values()) and not any(v[1] for v in r3.values())
    # ④ run_transaction: 첫 시도에 서버가 40P01을 내도록 하고 재시도 로그 확인
    calls = [0]
    tag = "TEST15-RETRY"

    def work(cur):
        db.execute(cur, db.Q["QRY-06"], ("ETCH-03",))
        eid = cur.fetchone()[0]
        calls[0] += 1
        if calls[0] == 1:
            cur.execute("DO $$ BEGIN RAISE EXCEPTION 'injected deadlock' USING ERRCODE = '40P01'; END $$")
        s = datetime.now(KST).replace(tzinfo=None) + timedelta(days=40)
        db.execute(cur, db.Q["QRY-11"], (eid, 5, s, s + timedelta(hours=2), tag))
        return cur.fetchone()

    buf = io.StringIO()
    with db.connect() as conn, contextlib.redirect_stderr(buf):
        res = db.run_transaction(conn, work)
    log = buf.getvalue().strip()
    n = q("SELECT count(*) FROM reservation WHERE purpose=%s", (tag,))[0][0]
    o4 = "40P01" in log and "1/3" in log and calls[0] == 2 and n == 1
    rec("TEST-15", o1 and o2 and o3 and o4,
        f"① 반대 순서: {r1} → 40P01로 중단된 쪽 {victims}, 커밋 {committed}. ② 재실행 {redo.get('R')}. ③ 같은 순서: {r3}. "
        f"④ 재시도 로그 `{log}`, 시도 {calls[0]}회, 예약 행 {n}건(중복·누락 없음)",
        note="DBeaver 수동 실험 대신 psycopg 연결 2개를 스레드로 실행. ④는 서버에서 ERRCODE 40P01 예외를 첫 시도에 발생시킴")


if __name__ == "__main__":
    only = set(sys.argv[2:])
    for name, fn in sorted((n, f) for n, f in globals().items() if re.fullmatch(r"t\d\d", n)):
        tid = "TEST-" + name[1:]
        if only and tid not in only:
            continue
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            rec(tid, False, f"스크립트 오류: {type(e).__name__}: {e}")
    reset()
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"ran_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "results": results}, f, ensure_ascii=False, indent=1)
    bad = [k for k, v in results.items() if not v["ok"]]
    print(f"\n합계 {len(results)}건: 통과 {len(results) - len(bad)}, 실패 {len(bad)} {bad}\n결과 파일: {os.path.relpath(OUT, ROOT)}")      # 저장소 기준 상대 경로 (로그에 절대 경로를 남기지 않음)
    sys.exit(1 if bad else 0)
