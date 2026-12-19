"""v2 구조 변경 검증 (reservation · maintenance · operator_qualification).

  .venv/bin/python tests/test_v2.py [결과.json]

1부  DB 제약·질의 검증: 한 트랜잭션 안에서 실행하고 마지막에 ROLLBACK (데이터 변화 없음)
2부  CLI 시나리오: 실제로 COMMIT 되므로 끝난 뒤 schema.sql + seed.sql 로 초기화할 것
"""
import os
import subprocess
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
import db  # noqa: E402

KST = ZoneInfo("Asia/Seoul")
results = []          # (TEST 번호, 통과 여부)
TAG = ["-"]


def section(tag, title):
    """이후 check()를 명세서의 TEST 번호(tag)로 집계한다."""
    TAG[0] = tag
    print(f"[{tag}] {title}")


def check(name, ok, detail=""):
    results.append((TAG[0], ok))
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"   -> {detail}"))


# ====================================================== 1부: DB 수준 ======
conn = db.connect()
cur = conn.cursor()


def one(sql, p=()):
    cur.execute(sql, p)
    return cur.fetchone()


def expect(name, sql, p=(), code=None):
    """code=None 이면 성공해야 하고, 아니면 해당 SQLSTATE 로 실패해야 한다."""
    cur.execute("SAVEPOINT t")
    got = None
    try:
        cur.execute(sql, p)
    except Exception as e:  # noqa: BLE001
        got = getattr(e, "sqlstate", type(e).__name__)
        cur.execute("ROLLBACK TO t")
    else:
        cur.execute("RELEASE t")
    check(name, got == code, f"기대 {code}, 실제 {got}")


EQ = lambda c: one("SELECT equipment_id FROM equipment WHERE equipment_code=%s", (c,))[0]  # noqa: E731
US = lambda l: one("SELECT user_id FROM app_user WHERE login_id=%s", (l,))[0]  # noqa: E731
ADMIN, KIM, LEE, CHO = US("admin"), US("op_kim"), US("op_lee"), US("op_cho")
E1, E2, E3, E4, E5 = EQ("ETCH-01"), EQ("ETCH-02"), EQ("ETCH-03"), EQ("CMP-01"), EQ("PVD-01")

RES = ("INSERT INTO reservation (equipment_id, user_id, start_at, end_at, purpose, status, reviewed_by, "
       "reviewed_at, cancelled_by, cancelled_by_maintenance_id, cancel_reason) "
       "VALUES (%s, %s, %s::timestamptz, %s::timestamptz, 'T', %s, %s, %s::timestamptz, %s, %s, %s)")
_n = [0]


def res_args(eq, status, rb=None, ra=None, cb=None, cm=None, reason=None):
    _n[0] += 1
    s = datetime(2030, 1, 1) + timedelta(days=_n[0])          # 서로 겹치지 않는 슬롯
    return (eq, KIM, s, s + timedelta(hours=2), status, rb, ra, cb, cm, reason)


section("TEST-18", "DB 제약 — reservation (BR-10)")
NOW = "2029-12-01 00:00+09"
expect("APPROVED인데 승인자 없음 → 거부", RES, res_args(E1, "APPROVED"), "23514")
expect("APPROVED + 승인자·시각 → 허용", RES, res_args(E1, "APPROVED", ADMIN, NOW))
expect("REJECTED + 처리자·시각 + 사유 → 허용", RES, res_args(E1, "REJECTED", ADMIN, NOW, reason="사유"))
expect("REJECTED인데 사유 없음 → 거부", RES, res_args(E1, "REJECTED", ADMIN, NOW), "23514")
expect("PENDING인데 처리자 있음 → 거부", RES, res_args(E1, "PENDING", ADMIN, NOW), "23514")
expect("CANCELLED + 취소자 + 사유 → 허용", RES, res_args(E1, "CANCELLED", cb=KIM, reason="취소"))
expect("CANCELLED인데 취소자·원인 모두 없음 → 거부", RES, res_args(E1, "CANCELLED", reason="취소"), "23514")
expect("CANCELLED인데 사유 없음 → 거부", RES, res_args(E1, "CANCELLED", cb=KIM), "23514")
expect("취소되지 않았는데 cancelled_by 있음 → 거부", RES, res_args(E1, "PENDING", cb=KIM), "23514")

section("TEST-22", "DB 제약 — maintenance 상태·시각, 예정 겹침, 복합 FK (장비 일치)")
MAINT = ("INSERT INTO maintenance (equipment_id, engineer_id, maint_type, description, planned_start_at, "
         "planned_end_at, start_at, end_at, status) VALUES (%s, 2, 'PM', 'T', %s::timestamptz, %s::timestamptz, "
         "%s::timestamptz, %s::timestamptz, %s) RETURNING maintenance_id")
T0 = datetime(2031, 1, 1, 9)


def m_args(eq, off_h, len_h, status, st=None, en=None):
    s = T0 + timedelta(hours=off_h)
    return (eq, s, s + timedelta(hours=len_h), st, en, status)


expect("SCHEDULED인데 실제 시작 시각 있음 → 거부", MAINT, m_args(E2, 0, 6, "SCHEDULED", st=T0), "23514")
expect("IN_PROGRESS인데 실제 시작 시각 없음 → 거부", MAINT, m_args(E2, 0, 6, "IN_PROGRESS"), "23514")
expect("DONE인데 종료 시각 없음 → 거부", MAINT, m_args(E2, 0, 6, "DONE", st=T0), "23514")
expect("SCHEDULED 등록 → 허용", MAINT, m_args(E2, 0, 6, "SCHEDULED"))
expect("겹치는 SCHEDULED → 거부(EXCLUDE)", MAINT, m_args(E2, 3, 6, "SCHEDULED"), "23P01")
expect("맞닿는 SCHEDULED → 허용", MAINT, m_args(E2, 6, 6, "SCHEDULED"))
expect("겹치는 CANCELLED → 허용(예정끼리만 금지)", MAINT, m_args(E2, 3, 6, "CANCELLED"))
expect("예정과 겹치는 즉시 시작(IN_PROGRESS) → 허용", MAINT, m_args(E2, 3, 6, "IN_PROGRESS", st=T0))
expect("같은 장비 IN_PROGRESS 2건 → 거부", MAINT, m_args(E2, 20, 2, "IN_PROGRESS", st=T0), "23505")

m1 = one(MAINT, m_args(E1, 0, 6, "IN_PROGRESS", st=T0))[0]   # 장비 ETCH-01 의 유지보수
m2 = one(MAINT, m_args(E3, 0, 6, "IN_PROGRESS", st=T0))[0]   # 장비 ETCH-03 의 유지보수
expect("같은 장비 유지보수로 자동 취소 기록 → 허용", RES, res_args(E1, "CANCELLED", cm=m1, reason="자동"))
expect("다른 장비 유지보수로 자동 취소 기록 → 거부(복합 FK)", RES, res_args(E1, "CANCELLED", cm=m2, reason="자동"), "23503")
expect("취소자와 원인 유지보수 동시 기록 → 거부", RES, res_args(E1, "CANCELLED", cb=KIM, cm=m1, reason="자동"), "23514")

section("TEST-20", "operator_qualification — 이력(PK)·기간 겹침·QRY-30·QRY-32")
QUAL = ("INSERT INTO operator_qualification (user_id, type_code, certified_at, expires_at, certified_by) "
        "VALUES (%s, 'LITHO', %s, %s, %s)")
expect("기존 자격과 겹치는 기간 → 거부(EXCLUDE)", QUAL, (CHO, "2026-06-01", "2029-01-01", ADMIN), "23P01")
expect("만료 다음 날부터 갱신(새 행) → 허용", QUAL, (CHO, "2026-12-01", "2028-11-30", ADMIN))
check("갱신 후에도 과거 자격 행이 남음 (2행)",
      one("SELECT count(*) FROM operator_qualification WHERE user_id=%s AND type_code='LITHO'", (CHO,))[0] == 2)
db.execute(cur, db.Q["QRY-31"], (CHO, "LITHO", datetime(2026, 12, 1).date(), datetime(2028, 12, 31).date(), ADMIN))
row = cur.fetchone()
check("같은 취득일 재등록은 정정(UPSERT), 행 수 그대로",
      row[3].isoformat() == "2028-12-31" and
      one("SELECT count(*) FROM operator_qualification WHERE user_id=%s AND type_code='LITHO'", (CHO,))[0] == 2)


def qual_ok(user, tcode, a, b):
    db.execute(cur, db.Q["QRY-30"], (user, tcode, a, b))
    return cur.fetchone() is not None


D = lambda s: datetime.strptime(s, "%Y-%m-%d").date()  # noqa: E731
check("QRY-30: 옛 자격 만료일~갱신 취득일에 걸친 기간(11-30~12-01) 허용", qual_ok(CHO, "LITHO", D("2026-11-30"), D("2026-12-01")))
check("QRY-30: 두 자격에 걸친 긴 기간 허용", qual_ok(CHO, "LITHO", D("2026-01-01"), D("2028-06-01")))
check("QRY-30: 첫 자격 이전으로 벗어나면 거부", not qual_ok(CHO, "LITHO", D("2024-11-30"), D("2025-01-02")))
check("QRY-30: 마지막 자격 이후로 벗어나면 거부", not qual_ok(CHO, "LITHO", D("2028-12-30"), D("2029-01-02")))
check("QRY-30: 자격 없는 종류는 거부", not qual_ok(US("op_jung"), "PVD", D("2027-01-01"), D("2027-01-02")))
expect("중간에 공백을 두고 자격 추가 → 허용", QUAL, (CHO, "2029-02-01", "2030-12-31", ADMIN))
check("QRY-30: 자격 사이 공백(2028-12-31~2029-02-01)이 낀 기간은 거부", not qual_ok(CHO, "LITHO", D("2028-12-25"), D("2029-02-05")))
db.execute(cur, db.Q["QRY-32"], ("op_cho", 3650))
exp_rows = [r[5].isoformat() for r in cur.fetchall()]
db.execute(cur, db.Q["QRY-32"], ("op_cho", None))
all_rows = [r[5].isoformat() for r in cur.fetchall()]
check("QRY-32: 만료 예정 조회는 더 새로운 자격이 있는 옛 자격을 모두 제외(최신 행만 남음)", exp_rows == ["2030-12-31"], exp_rows)
check("QRY-32: 전체 조회에는 옛 자격도 이력으로 표시", "2026-11-30" in all_rows, all_rows)

section("TEST-19", "유지보수 차단 구간 — QRY-09 / QRY-04 (BR-3)")
now = datetime.now(KST)
cur.execute("DELETE FROM reservation WHERE purpose='T'")
cur.execute("DELETE FROM maintenance WHERE description='T'")
cur.execute(MAINT, (E1, now - timedelta(hours=5), now - timedelta(hours=1), now - timedelta(hours=5), None, "IN_PROGRESS"))
cur.execute(MAINT, (E3, now + timedelta(days=2), now + timedelta(days=2, hours=6), None, None, "SCHEDULED"))
cur.execute(MAINT, (E4, now + timedelta(days=2), now + timedelta(days=2, hours=6), None, None, "SCHEDULED"))
cur.execute("UPDATE maintenance SET status='CANCELLED' WHERE equipment_id=%s AND description='T'", (E4,))


def qry09(eq, a, b):
    db.execute(cur, db.Q["QRY-09"], (eq, a, b))
    return cur.fetchall()


far = now + timedelta(days=30)
check("지연된 IN_PROGRESS(예정 종료 1시간 전)는 먼 미래 예약도 차단", len(qry09(E1, far, far + timedelta(hours=2))) == 1)
check("SCHEDULED 구간과 겹치면 차단", len(qry09(E3, now + timedelta(days=2, hours=1), now + timedelta(days=2, hours=2))) == 1)
check("SCHEDULED 구간 앞은 통과", len(qry09(E3, now + timedelta(days=1), now + timedelta(days=1, hours=2))) == 0)
check("CANCELLED 예정은 차단하지 않음", len(qry09(E4, now + timedelta(days=2, hours=1), now + timedelta(days=2, hours=2))) == 0)
db.execute(cur, db.Q["QRY-04"], (now + timedelta(days=2, hours=1), now + timedelta(days=2, hours=2), None))
avail = {r[0] for r in cur.fetchall()}
check("QRY-04: 예정 구간의 ETCH-03 제외, 취소된 예정의 CMP-01은 포함", "ETCH-03" not in avail and "CMP-01" in avail, sorted(avail))
db.execute(cur, db.Q["QRY-04"], (far, far + timedelta(hours=2), None))
check("QRY-04: 지연된 진행 중 유지보수 장비(ETCH-01)는 먼 미래에도 제외", "ETCH-01" not in {r[0] for r in cur.fetchall()})

section("TEST-22", "QRY-22 자동 취소 — 가동 기록이 있는 예약 제외 + 복합 FK 기록")
cur.execute(MAINT, (E5, now, now + timedelta(hours=10), now, None, "IN_PROGRESS"))
mid = cur.fetchone()[0]
H = lambda h: now + timedelta(hours=h)  # noqa: E731
RES2 = ("INSERT INTO reservation (equipment_id, user_id, start_at, end_at, purpose, status, reviewed_by, reviewed_at) "
        "VALUES (%s, %s, %s, %s, 'T', %s, %s, %s) RETURNING reservation_id")
cur.execute(RES2, (E5, LEE, H(-1), H(1), "APPROVED", ADMIN, H(-3)));  ra = cur.fetchone()[0]   # 가동 중
cur.execute(RES2, (E5, LEE, H(2), H(4), "PENDING", None, None));      rb = cur.fetchone()[0]
cur.execute(RES2, (E5, LEE, H(5), H(6), "APPROVED", ADMIN, H(-2)));   rc = cur.fetchone()[0]
cur.execute("INSERT INTO operation_log (reservation_id) VALUES (%s)", (ra,))
db.execute(cur, db.Q["QRY-22"], (E5, now, H(10), mid))
cancelled = {r[0] for r in cur.fetchall()}
check("QRY-22: 가동 기록이 없는 예약 2건만 취소", cancelled == {rb, rc}, cancelled)
check("QRY-22: 가동 중 예약은 APPROVED 그대로", one("SELECT status FROM reservation WHERE reservation_id=%s", (ra,))[0] == "APPROVED")
cb, cm, why = one("SELECT cancelled_by, cancelled_by_maintenance_id, cancel_reason FROM reservation WHERE reservation_id=%s", (rb,))
check("QRY-22: 원인 유지보수를 FK 컬럼에 기록(문자열만이 아님)", cb is None and cm == mid and f"#{mid}" in why, (cb, cm, why))
db.execute(cur, db.Q["QRY-10"], (E5, now, H(10)))
check("QRY-10: 취소 후에도 남은 겹침(가동 중 예약)을 감지 → 호출 쪽에서 거부", [r[0] for r in cur.fetchall()] == [ra])

conn.rollback()
conn.close()

# ======================================================= 2부: CLI ========
print("== 2부: CLI 시나리오 (COMMIT 됨)")
section("TEST-18", "반려·취소 구분 (CLI)")
PY = sys.executable


def cli(user, *args):
    env = dict(os.environ, EQ_USER=user, EQ_PASSWORD="pass1234")
    p = subprocess.run([PY, os.path.join(ROOT, "src", "app.py"), *args], env=env, capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr).strip()


c2 = db.connect()


def q(sql, p=()):
    cc = c2.cursor()
    cc.execute(sql, p)
    r = cc.fetchall()
    c2.rollback()
    return r


def rid_of(out):
    return int(out.split("#")[1].split()[0])


def ok(name, rc_out, want_ok=True, contains=""):
    rc, out = rc_out
    good = (rc == 0) == want_ok and contains in out
    check(name, good, out.replace("\n", " | ")[:200])
    return out


ETCH3_HIST = lambda: q("SELECT count(*) FROM equipment_status_history h JOIN equipment e USING (equipment_id) "  # noqa: E731
                       "WHERE e.equipment_code='ETCH-03'")[0][0]

o = ok("예약 신청 r1 (ETCH-03 01-12 09~12)", cli("op_kim", "reserve", "create", "ETCH-03", "--from", "2027-01-12 09:00", "--to", "2027-01-12 12:00", "--purpose", "T1"), contains="[OK]"); r1 = rid_of(o)
o = ok("예약 신청 r2 (01-12 13~15)", cli("op_kim", "reserve", "create", "ETCH-03", "--from", "2027-01-12 13:00", "--to", "2027-01-12 15:00", "--purpose", "T2"), contains="[OK]"); r2 = rid_of(o)
ok("r2 승인", cli("admin", "reserve", "approve", str(r2)), contains="[OK]")
o = ok("예약 신청 r3 (01-13)", cli("op_kim", "reserve", "create", "ETCH-03", "--from", "2027-01-13 09:00", "--to", "2027-01-13 11:00", "--purpose", "T3"), contains="[OK]"); r3 = rid_of(o)
ok("r3 반려", cli("admin", "reserve", "reject", str(r3), "--reason", "테스트 반려"), contains="[OK]")
st, rb_, ra_, why = q("SELECT status, reviewed_by, reviewed_at, cancel_reason FROM reservation WHERE reservation_id=%s", (r3,))[0]
check("반려 → REJECTED + 처리자·시각·사유(접두어 없음), 취소자 없음",
      st == "REJECTED" and rb_ is not None and ra_ is not None and why == "테스트 반려" and
      q("SELECT cancelled_by, cancelled_by_maintenance_id FROM reservation WHERE reservation_id=%s", (r3,))[0] == (None, None))
st, rb_, ra_ = q("SELECT status, reviewed_by, reviewed_at FROM reservation WHERE reservation_id=%s", (r2,))[0]
check("승인 → APPROVED + reviewed_by·reviewed_at 기록", st == "APPROVED" and rb_ is not None and ra_ is not None)
ok("승인된 예약은 반려할 수 없음", cli("admin", "reserve", "reject", str(r2), "--reason", "x"), want_ok=False, contains="[ERROR]")
ok("반려된 예약은 취소할 수 없음", cli("op_kim", "reserve", "cancel", str(r3), "--reason", "x"), want_ok=False, contains="[ERROR]")
o = ok("예약 신청 r4 (01-14)", cli("op_kim", "reserve", "create", "ETCH-03", "--from", "2027-01-14 09:00", "--to", "2027-01-14 11:00", "--purpose", "T4"), contains="[OK]"); r4 = rid_of(o)
ok("r4 본인 취소", cli("op_kim", "reserve", "cancel", str(r4), "--reason", "본인 취소"), contains="[OK]")
st, cb_, cm_ = q("SELECT status, cancelled_by, cancelled_by_maintenance_id FROM reservation WHERE reservation_id=%s", (r4,))[0]
check("본인 취소 → CANCELLED + cancelled_by=본인, 원인 유지보수 없음",
      st == "CANCELLED" and cb_ == q("SELECT user_id FROM app_user WHERE login_id='op_kim'")[0][0] and cm_ is None)

section("TEST-16", "예정 유지보수 등록·자동 취소·차단")
h0 = ETCH3_HIST()
o = ok("예정 PM 등록(01-12 08:00, 10시간) → 겹치는 r1·r2 자동 취소",
       cli("eng_park", "maint", "schedule", "ETCH-03", "--type", "PM", "--from", "2027-01-12 08:00", "--hours", "10", "--desc", "T 예정 PM"), contains="자동 취소")
mid = rid_of(o)
check("예정 등록: SCHEDULED, 실제 시작 NULL, 장비 IDLE, 상태 이력 변화 없음",
      q("SELECT status, start_at IS NULL FROM maintenance WHERE maintenance_id=%s", (mid,))[0] == ("SCHEDULED", True) and
      q("SELECT status FROM equipment WHERE equipment_code='ETCH-03'")[0][0] == "IDLE" and ETCH3_HIST() == h0)
rows = q("SELECT status, cancelled_by, cancelled_by_maintenance_id FROM reservation WHERE reservation_id IN (%s,%s) ORDER BY 1", (r1, r2))
check("자동 취소된 r1·r2: CANCELLED + cancelled_by_maintenance_id=예정 PM, 취소자 NULL",
      rows == [("CANCELLED", None, mid), ("CANCELLED", None, mid)], rows)
ok("예정 구간에 예약 신청 → 거부(BR-3)", cli("op_kim", "reserve", "create", "ETCH-03", "--from", "2027-01-12 10:00", "--to", "2027-01-12 11:00", "--purpose", "x"), want_ok=False, contains="[ERROR]")
rc, out = cli("op_kim", "equip", "available", "--from", "2027-01-12 10:00", "--to", "2027-01-12 11:00", "--type", "ETCH")
check("equip available: 예정 구간의 ETCH-03 제외", rc == 0 and "ETCH-03" not in out and "ETCH-01" in out, out[:150])
n = q("SELECT count(*) FROM maintenance")[0][0]
ok("겹치는 예정 PM 등록 → 거부", cli("eng_park", "maint", "schedule", "ETCH-03", "--type", "PM", "--from", "2027-01-12 12:00", "--hours", "2", "--desc", "x"), want_ok=False, contains="[ERROR]")
check("거부된 등록은 행을 남기지 않음", q("SELECT count(*) FROM maintenance")[0][0] == n)

section("TEST-21", "--fail-at 검증")
o = ok("예약 신청 r5 (ETCH-02 01-20)", cli("op_kim", "reserve", "create", "ETCH-02", "--from", "2027-01-20 09:00", "--to", "2027-01-20 11:00", "--purpose", "T5"), contains="[OK]"); r5 = rid_of(o)
ok("--fail-at cancel(예약 취소 직후 오류) → 전체 ROLLBACK", cli("eng_park", "maint", "schedule", "ETCH-02", "--type", "PM", "--from", "2027-01-20 08:00", "--hours", "6", "--desc", "x", "--fail-at", "cancel"), want_ok=False, contains="ROLLBACK")
check("ROLLBACK 후 r5 PENDING 그대로, 유지보수 행 없음",
      q("SELECT status FROM reservation WHERE reservation_id=%s", (r5,))[0][0] == "PENDING" and
      q("SELECT count(*) FROM maintenance m JOIN equipment e USING (equipment_id) WHERE e.equipment_code='ETCH-02' AND m.status='SCHEDULED'")[0][0] == 0)
rc, out = cli("eng_park", "maint", "schedule", "ETCH-02", "--type", "PM", "--from", "2027-01-20 08:00", "--hours", "6", "--desc", "x", "--fail-at", "after_cancel")
check("잘못된 단계명(after_cancel)은 실행 전에 거부(exit 2)", rc == 2 and "유효한 단계" in out, out)

section("TEST-16", "예정 시작·완료·취소")
h0 = ETCH3_HIST()
ok("예정 PM 시작(maint begin)", cli("eng_park", "maint", "begin", str(mid)), contains="[OK]")
check("begin → IN_PROGRESS + 시작 시각, 장비 MAINTENANCE, 이력 1건 추가",
      q("SELECT status, start_at IS NOT NULL FROM maintenance WHERE maintenance_id=%s", (mid,))[0] == ("IN_PROGRESS", True) and
      q("SELECT status FROM equipment WHERE equipment_code='ETCH-03'")[0][0] == "MAINTENANCE" and ETCH3_HIST() == h0 + 1)
ok("이미 시작한 유지보수를 다시 begin → 거부", cli("eng_park", "maint", "begin", str(mid)), want_ok=False, contains="[ERROR]")
ok("maint done", cli("eng_park", "maint", "done", str(mid)), contains="[OK]")
check("완료 → DONE, 장비 IDLE", q("SELECT status FROM maintenance WHERE maintenance_id=%s", (mid,))[0][0] == "DONE" and
      q("SELECT status FROM equipment WHERE equipment_code='ETCH-03'")[0][0] == "IDLE")
o = ok("예정 PM 등록(02-01)", cli("eng_park", "maint", "schedule", "ETCH-03", "--type", "PM", "--from", "2027-02-01 08:00", "--hours", "4", "--desc", "T 취소용"), contains="[OK]"); mid2 = rid_of(o)
ok("예정 유지보수 취소(maint cancel)", cli("eng_park", "maint", "cancel", str(mid2)), contains="[OK]")
ok("이미 취소된 예정을 다시 취소 → 거부", cli("eng_park", "maint", "cancel", str(mid2)), want_ok=False, contains="[ERROR]")
check("예정 취소는 이전에 취소된 예약을 되살리지 않음", q("SELECT status FROM reservation WHERE reservation_id=%s", (r1,))[0][0] == "CANCELLED")
rc, out = cli("eng_park", "maint", "history", "ETCH-03")
check("maint history: 계획·실제 시각, 상태(DONE·CANCELLED) 표시", rc == 0 and "계획 시작" in out and "DONE" in out and "CANCELLED" in out, out[:200])

section("TEST-17", "가동 중 예약은 자동 취소하지 않고 유지보수 등록을 거부")
t = (datetime.now(KST) + timedelta(minutes=10)).replace(second=0, microsecond=0, tzinfo=None)
f = lambda d: d.strftime("%Y-%m-%d %H:%M")  # noqa: E731
o = ok("가동용 예약 r6 (ETCH-02, 지금+10분 ~ +2시간)", cli("op_kim", "reserve", "create", "ETCH-02", "--from", f(t), "--to", f(t + timedelta(hours=2)), "--purpose", "T6"), contains="[OK]"); r6 = rid_of(o)
ok("r6 승인", cli("admin", "reserve", "approve", str(r6)), contains="[OK]")
ok("r6 가동 시작 → 장비 RUNNING", cli("op_kim", "op", "start", str(r6)), contains="RUNNING")
n = q("SELECT count(*) FROM maintenance")[0][0]
ok("가동 중 예약과 겹치는 예정 PM 등록 → 거부", cli("eng_park", "maint", "schedule", "ETCH-02", "--type", "PM", "--from", f(t + timedelta(minutes=20)), "--hours", "3", "--desc", "x"), want_ok=False, contains="[ERROR]")
check("거부 후 r6 APPROVED·가동 기록 유지, 유지보수 행 없음, 장비 RUNNING",
      q("SELECT status FROM reservation WHERE reservation_id=%s", (r6,))[0][0] == "APPROVED" and
      q("SELECT count(*) FROM operation_log WHERE reservation_id=%s", (r6,))[0][0] == 1 and
      q("SELECT count(*) FROM maintenance")[0][0] == n and
      q("SELECT status FROM equipment WHERE equipment_code='ETCH-02'")[0][0] == "RUNNING")
o = ok("가동과 겹치지 않는 예정 PM(내일) 등록은 성공", cli("eng_park", "maint", "schedule", "ETCH-02", "--type", "PM", "--from", f(t + timedelta(days=1)), "--hours", "3", "--desc", "T RUNNING begin"), contains="[OK]"); mid3 = rid_of(o)
ok("RUNNING 장비에서 maint begin → 거부(BR-4)", cli("eng_park", "maint", "begin", str(mid3)), want_ok=False, contains="RUNNING")
ok("r6 가동 종료", cli("op_kim", "op", "end", str(r6), "--wafers", "5"), contains="[OK]")
ok("가동 종료 후 maint begin → 성공", cli("eng_park", "maint", "begin", str(mid3)), contains="[OK]")
ok("maint done", cli("eng_park", "maint", "done", str(mid3)), contains="[OK]")

section("TEST-20", "자격 이력 (CLI)")
CNT = lambda: q("SELECT count(*) FROM operator_qualification q JOIN app_user u USING (user_id) "  # noqa: E731
                "WHERE u.login_id='op_cho' AND q.type_code='LITHO'")[0][0]
ok("만료된 op_cho가 LITHO-02 예약 → 거부", cli("op_cho", "reserve", "create", "LITHO-02", "--from", "2027-01-12 09:00", "--to", "2027-01-12 11:00", "--purpose", "x"), want_ok=False, contains="[ERROR]")
ok("자격 갱신(새 취득일)", cli("admin", "qual", "grant", "op_cho", "LITHO", "--from", "2026-12-18", "--to", "2028-12-17"), contains="[OK]")
check("갱신 후 자격 2행 (옛 행 보존)", CNT() == 2 and q("SELECT count(*) FROM operator_qualification q JOIN app_user u USING (user_id) WHERE u.login_id='op_cho' AND q.expires_at='2026-11-30'")[0][0] == 1)
ok("기간이 겹치는 자격 등록 → 거부", cli("admin", "qual", "grant", "op_cho", "LITHO", "--from", "2026-06-01", "--to", "2027-06-01"), want_ok=False, contains="겹칩니다")
check("거부 후에도 2행", CNT() == 2)
ok("같은 취득일 재등록은 정정", cli("admin", "qual", "grant", "op_cho", "LITHO", "--from", "2026-12-18", "--to", "2028-12-31"), contains="[OK]")
check("정정 후에도 2행", CNT() == 2)
rc, out = cli("admin", "qual", "list", "--user", "op_cho", "--expiring", "3650")
check("qual list --expiring: 갱신된 옛 자격(2026-11-30) 제외", rc == 0 and "2026-11-30" not in out and "2028-12-31" in out, out)
ok("갱신 후 op_cho가 LITHO-02 예약 → 성공", cli("op_cho", "reserve", "create", "LITHO-02", "--from", "2027-01-12 09:00", "--to", "2027-01-12 11:00", "--purpose", "T 자격"), contains="[OK]")
ok("취득일보다 이른 만료일 → 거부", cli("admin", "qual", "grant", "op_cho", "LITHO", "--from", "2030-01-02", "--to", "2030-01-01"), want_ok=False, contains="[ERROR]")

c2.close()
bad = sum(1 for _, o in results if not o)
print("\n== TEST 번호별 집계")
for t in sorted({t for t, _ in results}):
    ok_n = sum(1 for tt, o in results if tt == t and o)
    all_n = sum(1 for tt, _ in results if tt == t)
    print(f"{t}: {ok_n}/{all_n}")
print(f"합계 {len(results)}건: 통과 {len(results) - bad}, 실패 {bad}")
if len(sys.argv) > 1:                       # 결과 JSON 저장 (문서 작성용)
    import json
    per = {t: [sum(1 for tt, o in results if tt == t and o), sum(1 for tt, _ in results if tt == t)]
           for t in sorted({t for t, _ in results})}
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        json.dump({"ran_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "per_test": per,
                   "total": [len(results) - bad, len(results)]}, f, ensure_ascii=False, indent=1)
sys.exit(1 if bad else 0)
