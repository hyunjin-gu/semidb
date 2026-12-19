"""업무 함수. CLI(equipment.py 등)와 웹(web.py)이 함께 쓴다.

- 출력하지 않고 값을 돌려주거나 db.AppError 계열 예외를 던진다.
- 변경 함수는 전부 db.run_transaction 안에서 실행하고, 첫 문장은 장비 행 잠금(장비 → 예약 순서)이다.
- hold, fail_at 은 CLI 시연 옵션(잠금 유지, 강제 오류).
- 시각 인자: 시간대 없는 datetime = 서울 시각(세션 시간대와 같음).
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import db
from db import Q, Conflict, StateError, ValidationError

KST = ZoneInfo("Asia/Seoul")
HISTORY_LIMIT = 50


# ------------------------------------------------------------ 공통 도우미 ----
def require_role(user, *roles):
    if roles and user["role"] not in roles:
        raise db.PermissionError(
            f"{user['login_id']}({user['role']})에게 권한 없음 — 필요: {'/'.join(roles)}")


def fmt(ts):
    """시각 표시. 시간대가 있으면 서울 시각으로 바꾼다."""
    return (ts.astimezone(KST) if ts.tzinfo else ts).strftime("%Y-%m-%d %H:%M")


def _now():
    return datetime.now(KST).replace(tzinfo=None)


def _read(conn, qid, params=()):
    """조회 1건 실행 후 열린 트랜잭션을 정리한다. (열 이름 목록, 행 목록)"""
    try:
        with conn.cursor() as cur:
            db.execute(cur, Q[qid], params)
            return [d.name for d in cur.description], cur.fetchall()
    finally:
        conn.rollback()


def _rows(conn, qid, params=()):
    return _read(conn, qid, params)[1]


def _dicts(conn, qid, params=()):
    cols, rows = _read(conn, qid, params)
    return [dict(zip(cols, r)) for r in rows]


def _paged(conn, qid, flt, size, page):
    """total 열이 있는 목록 질의(마지막 인자 = 크기, 쪽). 범위를 넘은 쪽이면 1쪽을 보여 준다."""
    page = max(page, 1)
    rows = _dicts(conn, qid, (*flt, size, page))
    if not rows and page > 1:
        page = 1
        rows = _dicts(conn, qid, (*flt, size, page))
    total = rows[0]["total"] if rows else 0
    return {"rows": rows, "total": total, "page": page, "pages": max(-(-total // size), 1)}


# ---------------------------------------------------------- 로그인·사용자 ----
def authenticate(conn, login_id, password):
    """QRY-01 (crypt 비교). 사용자 dict 반환."""
    rows = _dicts(conn, "QRY-01", (login_id, password))
    if not rows:
        raise db.PermissionError("로그인 실패: 아이디/비밀번호 확인 또는 비활성 계정")
    return rows[0]


def get_active_user(conn, user_id):
    """QRY-42. 비활성화됐으면 None."""
    rows = _dicts(conn, "QRY-42", (user_id,))
    return rows[0] if rows else None


def list_users(conn, user, keyword=None, role=None, page=1, size=db.PAGE_SIZE):
    """QRY-40"""
    require_role(user, "ADMIN")
    return _paged(conn, "QRY-40", (keyword, role), size, page)


def deactivate_user(conn, user, login_id):
    """QRY-29, 39 — is_active=FALSE. 본인 계정은 막는다(마지막 관리자가 사라지지 않도록)."""
    require_role(user, "ADMIN")
    if login_id == user["login_id"]:
        raise ValidationError("본인 계정은 비활성화할 수 없습니다")

    def work(cur):
        db.execute(cur, Q["QRY-39"], (login_id,))
        if cur.fetchone() is None:
            raise StateError(f"없거나 이미 비활성인 사용자: {login_id}")

    db.run_transaction(conn, work)


# ------------------------------------------------------------------ 장비 ----
def list_equipment_types(conn):
    """QRY-43"""
    return _dicts(conn, "QRY-43")


def search_equipment(conn, type_code=None, status=None, keyword=None, sort="code", page=1, size=db.PAGE_SIZE):
    """QRY-03, 02"""
    flt, page = (type_code, status, keyword), max(page, 1)
    total = _rows(conn, "QRY-03", flt)[0][0]
    rows = _dicts(conn, "QRY-02", (*flt, sort, size, page))
    return {"rows": rows, "total": total, "page": page, "pages": max(-(-total // size), 1)}


def get_equipment(conn, code):
    """QRY-44"""
    rows = _dicts(conn, "QRY-44", (code,))
    if not rows:
        raise ValidationError(f"없는 장비: {code}")
    return rows[0]


def find_available_equipment(conn, start, end, type_code=None):
    """QRY-04"""
    if end <= start:
        raise ValidationError("종료 시각은 시작 시각보다 늦어야 합니다")
    return _dicts(conn, "QRY-04", (start, end, type_code))


def register_equipment(conn, user, code, type_code, name, location, installed, *, hold=0, fail_at=None):
    """QRY-29, 05. equipment_id 반환."""
    require_role(user, "ADMIN")

    def work(cur):
        db.execute(cur, Q["QRY-05"], (code, type_code, name, location, installed))
        eid = cur.fetchone()[0]
        db.demo_fail("insert", fail_at)
        db.demo_hold(hold)
        return eid

    try:
        return db.run_transaction(conn, work)
    except Conflict:
        raise Conflict(f"이미 존재하는 장비 코드: {code}")
    except ValidationError as e:  # 없는 종류 코드(FK) 등
        raise ValidationError(f"{e} (종류 코드 {type_code} 확인)")


def update_equipment(conn, user, code, name, location):
    """QRY-29, 06, 38 — 이름·위치 수정"""
    require_role(user, "ADMIN")

    def work(cur):
        eid, _type, _status = _lock_equipment(cur, code)
        db.execute(cur, Q["QRY-38"], (eid, name, location))
        if cur.fetchone() is None:
            raise StateError(f"{code}를 수정할 수 없습니다")

    db.run_transaction(conn, work)


def _lock_equipment(cur, code):
    """QRY-06 장비 행 잠금. (equipment_id, type_code, status)"""
    db.execute(cur, Q["QRY-06"], (code,))
    row = cur.fetchone()
    if row is None:
        raise ValidationError(f"없는 장비: {code}")
    return row


def _set_status(cur, user, eid, old, new, reason, error="장비 상태가 그 사이 바뀌었습니다"):
    """QRY-07 조건부 상태 변경 + QRY-08 이력 (BR-8)"""
    db.execute(cur, Q["QRY-07"], (eid, new, old))
    if cur.rowcount == 0:
        raise StateError(error)
    db.execute(cur, Q["QRY-08"], (eid, old, new, user["user_id"], reason))


def change_equipment_status(conn, user, code, new, reason, *, hold=0, fail_at=None):
    """QRY-29, 06, 07, 08 — IDLE↔DOWN 수동 전환만 허용. 이전 상태 반환."""
    require_role(user, "ENGINEER", "ADMIN")
    if new not in ("IDLE", "DOWN"):
        raise ValidationError("상태는 IDLE 또는 DOWN으로만 바꿀 수 있습니다")

    def work(cur):
        eid, _type, old = _lock_equipment(cur, code)
        db.demo_fail("lock", fail_at)
        if old not in ("IDLE", "DOWN"):
            raise StateError(f"{code}는 {old} 상태 — 가동·유지보수 기능으로만 변경 가능")
        if old == new:
            raise StateError(f"{code}는 이미 {new} 상태")
        db.execute(cur, Q["QRY-07"], (eid, new, old))
        if cur.rowcount == 0:
            raise StateError("장비 상태가 그 사이 바뀌었습니다")
        db.demo_fail("update", fail_at)
        db.execute(cur, Q["QRY-08"], (eid, old, new, user["user_id"], reason))
        db.demo_fail("history", fail_at)
        db.demo_hold(hold)
        return old

    return db.run_transaction(conn, work)


# ------------------------------------------------------------------ 자격 ----
def grant_qualification(conn, user, login_id, type_code, start, end, *, hold=0, fail_at=None):
    """QRY-29, 37, 31. (user_id, type_code, 취득일, 만료일) 반환."""
    require_role(user, "ADMIN")
    if end <= start:
        raise ValidationError("만료일은 취득일보다 늦어야 합니다")

    def work(cur):
        db.execute(cur, Q["QRY-37"], (login_id,))
        row = cur.fetchone()
        if row is None:
            raise ValidationError(f"없거나 비활성인 사용자: {login_id}")
        db.execute(cur, Q["QRY-31"], (row[0], type_code, start, end, user["user_id"]))
        res = cur.fetchone()
        db.demo_fail("upsert", fail_at)
        db.demo_hold(hold)
        return res

    try:
        return db.run_transaction(conn, work)
    except Conflict as err:  # ex_qualification_no_overlap (23P01)
        raise Conflict(f"{login_id}의 {type_code} 자격 기간이 기존 자격과 겹칩니다 — 갱신은 기존 만료일 다음 날 이후를 "
                       f"취득일로 등록하세요 (같은 취득일이면 정정). {err}")


def list_qualifications(conn, user, login_id=None, expiring=None):
    """QRY-32 — 일반 작업자는 본인 것만 조회"""
    if user["role"] == "OPERATOR":
        if login_id and login_id != user["login_id"]:
            raise db.PermissionError("OPERATOR는 본인 자격만 조회할 수 있습니다")
        login_id = user["login_id"]
    return _dicts(conn, "QRY-32", (login_id, expiring))


# ------------------------------------------------------------------ 예약 ----
def _lock_by_reservation(cur, rid):
    """QRY-12 예약 기준 장비 행 잠금. (equipment_id, type_code, status)"""
    db.execute(cur, Q["QRY-12"], (rid,))
    row = cur.fetchone()
    if row is None:
        raise ValidationError(f"없는 예약: #{rid}")
    return row


def create_reservation(conn, user, code, start, end, purpose, *, hold=0, fail_at=None):
    """QRY-29, 06, 30, 09, 10, 11. (reservation_id, status) 반환."""
    # BR-2 (프로그램 검사; 종료>시작·12시간은 DB CHECK가 최종 방어)
    if end <= start:
        raise ValidationError("종료 시각은 시작 시각보다 늦어야 합니다")
    if end - start > timedelta(hours=12):
        raise ValidationError("예약은 최대 12시간까지입니다")
    if start <= _now():
        raise ValidationError("시작 시각은 현재 이후여야 합니다")

    def work(cur):
        eid, type_code, status = _lock_equipment(cur, code)        # 장비 행 잠금
        db.demo_fail("lock", fail_at)
        if status == "DOWN":                                       # BR-3
            raise ValidationError(f"{code}는 DOWN 상태라 예약할 수 없습니다")
        db.execute(cur, Q["QRY-30"], (user["user_id"], type_code, start.date(), end.date()))
        if cur.fetchone() is None:                                 # BR-9
            raise db.QualificationError(
                f"{type_code} 장비 사용 자격이 예약 기간({start.date()}~{end.date()}) 내내 유효하지 않습니다")
        db.demo_fail("qualification", fail_at)
        db.execute(cur, Q["QRY-09"], (eid, start, end))            # BR-3
        m = cur.fetchone()
        if m:
            raise ValidationError(f"유지보수 #{m[0]}(종료 예정 {fmt(m[1])})와 시간이 겹칩니다")
        db.execute(cur, Q["QRY-10"], (eid, start, end))            # BR-1
        o = cur.fetchone()
        if o:
            raise Conflict(f"예약 #{o[0]}({fmt(o[1])} ~ {fmt(o[2])}, {o[3]})와 시간이 겹칩니다")
        db.demo_fail("check", fail_at)
        db.execute(cur, Q["QRY-11"], (eid, user["user_id"], start, end, purpose))
        res = cur.fetchone()
        db.demo_fail("insert", fail_at)
        db.demo_hold(hold)
        return res

    return db.run_transaction(conn, work)


def approve_reservation(conn, user, rid, *, hold=0, fail_at=None):
    """QRY-29, 12, 13, 09, 14"""
    require_role(user, "ADMIN")

    def work(cur):
        eid, _type, eq_status = _lock_by_reservation(cur, rid)     # 장비 → 예약 순서
        db.demo_fail("lock", fail_at)
        db.execute(cur, Q["QRY-13"], (rid,))
        r = cur.fetchone()
        if r[5] != "PENDING":
            raise StateError(f"예약 #{rid}는 {r[5]} 상태 — PENDING만 승인할 수 있습니다")
        if eq_status == "DOWN":                                    # BR-3
            raise ValidationError("장비가 DOWN 상태라 승인할 수 없습니다")
        db.execute(cur, Q["QRY-09"], (eid, r[3], r[4]))
        m = cur.fetchone()
        if m:
            raise ValidationError(f"유지보수 #{m[0]}와 시간이 겹쳐 승인할 수 없습니다")
        db.demo_fail("check", fail_at)
        db.execute(cur, Q["QRY-14"], (rid, user["user_id"]))
        if cur.fetchone() is None:
            raise StateError(f"예약 #{rid}는 이미 처리되었습니다")
        db.demo_fail("update", fail_at)
        db.demo_hold(hold)

    db.run_transaction(conn, work)


def reject_reservation(conn, user, rid, reason, *, hold=0, fail_at=None):
    """QRY-29, 12, 33"""
    require_role(user, "ADMIN")

    def work(cur):
        _lock_by_reservation(cur, rid)
        db.demo_fail("lock", fail_at)
        db.execute(cur, Q["QRY-33"], (rid, user["user_id"], reason))
        if cur.fetchone() is None:
            raise StateError(f"예약 #{rid}를 반려할 수 없습니다 (PENDING 상태만 반려 가능)")
        db.demo_fail("update", fail_at)
        db.demo_hold(hold)

    db.run_transaction(conn, work)


def cancel_reservation(conn, user, rid, reason, *, hold=0, fail_at=None):
    """QRY-29, 12, 15"""
    def work(cur):
        _lock_by_reservation(cur, rid)
        db.demo_fail("lock", fail_at)
        db.execute(cur, Q["QRY-15"], (rid, user["user_id"], reason, user["role"] == "ADMIN"))
        if cur.fetchone() is None:                                 # BR-7
            raise StateError(f"예약 #{rid}를 취소할 수 없습니다 (본인 예약 아님, PENDING·APPROVED 아님, 또는 가동 기록 있음)")
        db.demo_fail("update", fail_at)
        db.demo_hold(hold)

    db.run_transaction(conn, work)


def list_reservations(conn, code, user_id, status, lo, hi, page=1, size=db.PAGE_SIZE):
    """QRY-16 (CLI 목록). [lo, hi)"""
    return _rows(conn, "QRY-16", (code, user_id, status, lo, hi, size, (max(page, 1) - 1) * size))


def search_reservations(conn, user, code=None, mine=True, status=None, date_from=None, date_to=None,
                        sort="start_desc", page=1, size=db.PAGE_SIZE):
    """QRY-41 — 전체 목록(mine=False)은 ADMIN만. 날짜는 시작 시각 기준, 종료일 포함."""
    if not mine:
        require_role(user, "ADMIN")
    if date_from and date_to and date_to < date_from:
        raise ValidationError("종료일은 시작일보다 빠를 수 없습니다")
    hi = date_to + timedelta(days=1) if date_to else None
    return _paged(conn, "QRY-41", (code, user["user_id"] if mine else None, status, date_from, hi, sort), size, page)


def list_upcoming_reservations(conn, code, limit=20):
    """QRY-16 — 장비의 앞으로 시작할 대기·승인 예약"""
    now = datetime.now(KST)
    rows = []
    for st in ("PENDING", "APPROVED"):
        rows += _dicts(conn, "QRY-16", (code, None, st, now, now + timedelta(days=3650), limit, 0))
    return sorted(rows, key=lambda r: r["start_at"])[:limit]


# ------------------------------------------------------------------ 가동 ----
def start_operation(conn, user, rid, *, hold=0, fail_at=None):
    """QRY-29, 12, 13, 30, 17, 07, 08  (BR-6, BR-9). (operation_id, started_at) 반환."""
    def work(cur):
        eid, type_code, eq_status = _lock_by_reservation(cur, rid)   # 장비 → 예약 순서
        db.demo_fail("lock", fail_at)
        db.execute(cur, Q["QRY-13"], (rid,))
        _, _, owner, start, end, status = cur.fetchone()
        now = datetime.now(KST)
        if owner != user["user_id"]:
            raise db.PermissionError(f"예약 #{rid}는 본인 예약이 아닙니다")
        if status != "APPROVED":
            raise StateError(f"예약 #{rid}는 {status} 상태 — APPROVED만 가동할 수 있습니다")
        if not (start - timedelta(minutes=15) <= now <= end):
            raise ValidationError(
                f"가동 가능 시간은 {fmt(start - timedelta(minutes=15))} ~ {fmt(end)} 입니다")
        if eq_status != "IDLE":
            raise StateError(f"장비가 {eq_status} 상태라 가동할 수 없습니다 (IDLE 필요)")
        db.execute(cur, Q["QRY-30"], (owner, type_code, now.date(), now.date()))   # BR-9
        if cur.fetchone() is None:
            raise db.QualificationError(f"{type_code} 장비 사용 자격이 오늘({now.date()}) 유효하지 않습니다")
        db.demo_fail("qualification", fail_at)
        db.execute(cur, Q["QRY-17"], (rid,))
        res = cur.fetchone()
        db.demo_fail("log", fail_at)
        _set_status(cur, user, eid, "IDLE", "RUNNING", f"가동 시작(예약 #{rid})")
        db.demo_fail("history", fail_at)
        db.demo_hold(hold)
        return res

    return db.run_transaction(conn, work)


def end_operation(conn, user, rid, wafers, result="NORMAL", note=None, *, hold=0, fail_at=None):
    """QRY-29, 12, 13(소유자 확인), 18, 19, 07, 08. (operation_id, started_at, ended_at) 반환."""
    if wafers < 0:
        raise ValidationError("웨이퍼 수는 0 이상이어야 합니다")
    if result not in ("NORMAL", "ABORTED"):
        raise ValidationError("결과는 NORMAL 또는 ABORTED여야 합니다")

    def work(cur):
        eid = _lock_by_reservation(cur, rid)[0]
        db.demo_fail("lock", fail_at)
        db.execute(cur, Q["QRY-13"], (rid,))
        owner = cur.fetchone()[2]
        if owner != user["user_id"] and user["role"] != "ADMIN":
            raise db.PermissionError(f"예약 #{rid}는 본인 예약이 아닙니다")
        db.execute(cur, Q["QRY-18"], (rid, wafers, result, note))
        r = cur.fetchone()
        if r is None:
            raise StateError(f"예약 #{rid}에 진행 중인 가동 기록이 없습니다")
        db.demo_fail("log", fail_at)
        db.execute(cur, Q["QRY-19"], (rid,))
        if cur.rowcount == 0:
            raise StateError(f"예약 #{rid}를 완료 처리할 수 없습니다")
        db.demo_fail("complete", fail_at)
        _set_status(cur, user, eid, "RUNNING", "IDLE", f"가동 종료(예약 #{rid}, {result})",
                    "장비가 RUNNING 상태가 아닙니다")
        db.demo_fail("history", fail_at)
        db.demo_hold(hold)
        return r

    return db.run_transaction(conn, work)


def list_operable_reservations(conn, user, limit=50):
    """QRY-45 — 가동 중이거나 가동을 기다리는 승인 예약. ADMIN은 전체, 나머지는 본인 것."""
    return _dicts(conn, "QRY-45", (None if user["role"] == "ADMIN" else user["user_id"], limit))


def get_usage_history(conn, code=None, login_id=None, limit=20, offset=0):
    """QRY-20"""
    return _dicts(conn, "QRY-20", (code, login_id, limit, offset))


# -------------------------------------------------------------- 유지보수 ----
def _lock_by_maintenance(cur, mid):
    """QRY-23 유지보수 기준 장비 행 잠금. (equipment_id, status)"""
    db.execute(cur, Q["QRY-23"], (mid,))
    row = cur.fetchone()
    if row is None:
        raise ValidationError(f"없는 유지보수: #{mid}")
    return row


def _cancel_overlapping(cur, eid, lo, hi, mid, fail_at):
    """QRY-22 자동 취소(가동 기록 있는 예약 제외) 후 QRY-10으로 남은 겹침을 확인한다 (BR-5).
    hi=None 이면 끝 없는 구간. 남은 겹침(= 가동 기록이 있는 예약)이 있으면 StateError → ROLLBACK.
    취소한 예약 번호 목록을 돌려준다."""
    db.execute(cur, Q["QRY-22"], (eid, lo, hi, mid))
    cancelled = [r[0] for r in cur.fetchall()]
    db.demo_fail("cancel", fail_at)
    db.execute(cur, Q["QRY-10"], (eid, lo, hi))
    r = cur.fetchone()
    if r:
        raise StateError(f"가동 기록이 있는 예약 #{r[0]}({r[3]}, {fmt(r[1])} ~ {fmt(r[2])})와 겹쳐 진행할 수 없습니다")
    return cancelled


def _check_hours(hours):
    if not hours > 0:
        raise ValidationError("유지보수 시간은 0보다 커야 합니다")


def start_maintenance(conn, user, code, maint_type, hours, desc, *, hold=0, fail_at=None):
    """QRY-29, 06, 21, 22, 10, 07, 08  (BR-4, BR-5) — 즉시 시작.
    dict(id, start, planned_end, old_status, cancelled) 반환."""
    require_role(user, "ENGINEER")
    _check_hours(hours)

    def work(cur):
        eid, _type, old = _lock_equipment(cur, code)               # 첫 문장: 장비 행 잠금
        db.demo_fail("lock", fail_at)
        if old == "RUNNING":                                       # BR-4
            raise StateError(f"{code}는 가동 중(RUNNING)이라 유지보수를 시작할 수 없습니다")
        if old == "MAINTENANCE":
            raise StateError(f"{code}는 이미 유지보수 중입니다 (장비당 1건)")
        db.execute(cur, Q["QRY-21"], (eid, user["user_id"], maint_type, desc, hours))
        mid, start, planned = cur.fetchone()
        db.demo_fail("insert", fail_at)
        cancelled = _cancel_overlapping(cur, eid, start, planned, mid, fail_at)
        _set_status(cur, user, eid, old, "MAINTENANCE", f"유지보수 시작 #{mid} ({maint_type})")
        db.demo_fail("history", fail_at)
        db.demo_hold(hold)
        return {"id": mid, "start": start, "planned_end": planned, "old_status": old, "cancelled": cancelled}

    return db.run_transaction(conn, work)


def schedule_maintenance(conn, user, code, maint_type, start, hours, desc, *, hold=0, fail_at=None):
    """QRY-29, 06, 09, 34, 22, 10  (BR-3, BR-4, BR-5) — 예정 등록. 장비 상태는 바꾸지 않는다.
    dict(id, start, planned_end, cancelled) 반환."""
    require_role(user, "ENGINEER")
    _check_hours(hours)
    if start <= _now():
        raise ValidationError("예정 시작 시각은 현재 이후여야 합니다")
    end = start + timedelta(hours=hours)

    def work(cur):
        eid = _lock_equipment(cur, code)[0]                        # 첫 문장: 장비 행 잠금
        db.demo_fail("lock", fail_at)
        db.execute(cur, Q["QRY-09"], (eid, start, end))            # 예정·진행 중 유지보수와 겹침
        m = cur.fetchone()
        if m:
            raise Conflict(f"유지보수 #{m[0]}({m[2]})와 계획 구간이 겹칩니다")
        db.execute(cur, Q["QRY-34"], (eid, user["user_id"], maint_type, desc, start, hours))
        mid, ps, pe = cur.fetchone()
        db.demo_fail("insert", fail_at)
        cancelled = _cancel_overlapping(cur, eid, ps, pe, mid, fail_at)
        db.demo_hold(hold)
        return {"id": mid, "start": ps, "planned_end": pe, "cancelled": cancelled}

    return db.run_transaction(conn, work)


def begin_maintenance(conn, user, mid, *, hold=0, fail_at=None):
    """QRY-29, 23, 35, 22, 10, 07, 08  (BR-4, BR-5, BR-8) — 예정 유지보수 시작.
    dict(id, start, planned_end, old_status, cancelled) 반환."""
    require_role(user, "ENGINEER")

    def work(cur):
        eid, old = _lock_by_maintenance(cur, mid)                  # 첫 문장: 장비 행 잠금
        db.demo_fail("lock", fail_at)
        if old in ("RUNNING", "MAINTENANCE"):                      # BR-4
            raise StateError(f"장비가 {old} 상태라 유지보수를 시작할 수 없습니다")
        db.execute(cur, Q["QRY-35"], (mid,))
        r = cur.fetchone()
        if r is None:
            raise StateError(f"유지보수 #{mid}는 예정(SCHEDULED) 상태가 아닙니다")
        _, start, planned_end = r
        db.demo_fail("update", fail_at)
        hi = planned_end if planned_end > start else None          # 예정 종료가 지났으면 끝 없는 구간
        cancelled = _cancel_overlapping(cur, eid, start, hi, mid, fail_at)
        _set_status(cur, user, eid, old, "MAINTENANCE", f"유지보수 시작 #{mid} (예정 시작)")
        db.demo_fail("history", fail_at)
        db.demo_hold(hold)
        return {"id": mid, "start": start, "planned_end": planned_end, "old_status": old, "cancelled": cancelled}

    return db.run_transaction(conn, work)


def cancel_scheduled_maintenance(conn, user, mid, *, hold=0, fail_at=None):
    """QRY-29, 23, 36 — 예정 취소(이미 자동 취소된 예약은 되살리지 않는다). (계획 시작, 계획 종료) 반환."""
    require_role(user, "ENGINEER")

    def work(cur):
        _lock_by_maintenance(cur, mid)
        db.demo_fail("lock", fail_at)
        db.execute(cur, Q["QRY-36"], (mid,))
        r = cur.fetchone()
        if r is None:
            raise StateError(f"유지보수 #{mid}는 예정(SCHEDULED) 상태가 아닙니다")
        db.demo_fail("update", fail_at)
        db.demo_hold(hold)
        return r[1], r[2]

    return db.run_transaction(conn, work)


def complete_maintenance(conn, user, mid, *, hold=0, fail_at=None):
    """QRY-29, 23, 24, 07, 08. (실제 시작, 실제 종료) 반환."""
    require_role(user, "ENGINEER")

    def work(cur):
        eid, status = _lock_by_maintenance(cur, mid)
        db.demo_fail("lock", fail_at)
        db.execute(cur, Q["QRY-24"], (mid,))
        r = cur.fetchone()
        if r is None:
            raise StateError(f"유지보수 #{mid}는 진행 중(IN_PROGRESS)이 아닙니다")
        db.demo_fail("update", fail_at)
        _set_status(cur, user, eid, "MAINTENANCE", "IDLE", f"유지보수 완료 #{mid}",
                    f"장비가 MAINTENANCE 상태가 아닙니다 ({status})")
        db.demo_fail("history", fail_at)
        db.demo_hold(hold)
        return r[1], r[2]

    return db.run_transaction(conn, work)


def list_maintenance(conn, code=None, status=None, page=1, size=db.PAGE_SIZE):
    """QRY-46"""
    return _paged(conn, "QRY-46", (code, status), size, page)


def get_maintenance_history(conn, code, limit=HISTORY_LIMIT):
    """QRY-25"""
    return _dicts(conn, "QRY-25", (code, limit))


def get_status_history(conn, code, date_from, date_to, limit=HISTORY_LIMIT):
    """QRY-26 — 종료일 포함"""
    return _dicts(conn, "QRY-26", (code, date_from, date_to + timedelta(days=1), limit))


# ------------------------------------------------------------------ 통계 ----
def _stats(conn, user, qid, date_from, date_to):
    require_role(user, "ADMIN")
    if date_to < date_from:
        raise ValidationError("종료일은 시작일보다 빠를 수 없습니다")
    return _dicts(conn, qid, (date_from, date_to + timedelta(days=1)))   # [시작, 종료+1일)


def _by_type(rows, type_name):
    return [r for r in rows if type_name is None or r["type_name"] == type_name]


def get_usage_statistics(conn, user, date_from, date_to, type_name=None):
    """QRY-27 장비별 가동률"""
    return _by_type(_stats(conn, user, "QRY-27", date_from, date_to), type_name)


def get_monthly_type_statistics(conn, user, date_from, date_to, type_name=None):
    """QRY-28 월별·장비 종류별"""
    return _by_type(_stats(conn, user, "QRY-28", date_from, date_to), type_name)


# ------------------------------------------- 웹 화면용 읽기 전용 조회 (1차 개선) ----
# 쪽 번호 보정(범위 밖 → 가까운 쪽)은 web.py가 한다. 여기서는 받은 쪽을 그대로 읽는다.
def search_equipment_sorted(conn, type_code=None, status=None, keyword=None, sort="code", direction="asc",
                            page=1, size=db.PAGE_SIZE):
    """QRY-03, 47 — 표 제목 정렬(오름/내림)"""
    flt = (type_code, status, keyword)
    total = _rows(conn, "QRY-03", flt)[0][0]
    return {"rows": _dicts(conn, "QRY-47", (*flt, sort, direction, size, max(page, 1))), "total": total}


def search_reservations_sorted(conn, user, code=None, mine=True, status=None, date_from=None, date_to=None,
                               sort="start", direction="desc", page=1, size=db.PAGE_SIZE):
    """QRY-48 — 전체 목록(mine=False)은 ADMIN만. 날짜는 시작 시각 기준, 종료일 포함."""
    if not mine:
        require_role(user, "ADMIN")
    if date_from and date_to and date_to < date_from:
        raise ValidationError("종료일은 시작일보다 빠를 수 없습니다")
    hi = date_to + timedelta(days=1) if date_to else None
    rows = _dicts(conn, "QRY-48", (code, user["user_id"] if mine else None, status, date_from, hi,
                                   sort, direction, size, max(page, 1)))
    return {"rows": rows, "total": rows[0]["total"] if rows else None}


def count_usage_history(conn, code=None, login_id=None):
    """QRY-49"""
    return _rows(conn, "QRY-49", (code, login_id))[0][0]


def list_reservable_equipment(conn, user):
    """QRY-50 — 신청 양식에 보일 장비(오늘 유효한 자격이 있는 종류)"""
    return _dicts(conn, "QRY-50", (user["user_id"],))


SCHEDULE_LABEL = {"PENDING": "승인 대기", "APPROVED": "승인됨", "SCHEDULED": "수리 예정", "IN_PROGRESS": "수리 중"}


def get_day_schedule(conn, user, code, day):
    """QRY-44, 51 — 신청 화면 일정 막대. 기간은 day 00:00 ~ 다음 날 24:00(자정을 넘는 신청의 겹침 확인용).
    다른 사람의 이름은 ADMIN에게만 돌려준다(본인 것은 본인에게 보임). 시각은 서울 시각."""
    get_equipment(conn, code)                                  # 없는 장비면 ValidationError
    lo = datetime(day.year, day.month, day.day)
    rows = _dicts(conn, "QRY-51", (code, lo, lo + timedelta(days=2)))
    admin = user["role"] == "ADMIN"
    out = []
    for r in rows:
        mine = r["owner_id"] == user["user_id"]
        out.append({"kind": r["kind"], "id": r["item_id"], "status": r["status"],
                    "label": SCHEDULE_LABEL.get(r["status"], r["status"]),
                    "start": fmt(r["start_at"]).replace(" ", "T"),
                    "end": fmt(r["end_at"]).replace(" ", "T") if r["end_at"] else None,
                    "mine": mine, "who": r["owner_name"] if (admin or mine) else None})
    return out


# ------------------------------------------------ 장비 일괄 등록 (엑셀·CSV, 관리자) ----
# 파일 읽기 → 미리보기(행마다 확인) → 등록(파일 전체를 트랜잭션 하나로). 한 대를 등록하는 규칙은
# register_equipment와 같다(QRY-05). 초기 상태가 고장(DOWN)이면 change_equipment_status와 같은
# _set_status(QRY-07 조건부 변경 + QRY-08 이력, BR-8)로 IDLE → DOWN을 남긴다.
import csv as _csv  # noqa: E402
import io as _io  # noqa: E402
import re as _re  # noqa: E402
from collections import Counter as _Counter  # noqa: E402
from datetime import date as _date  # noqa: E402

import psycopg as _psycopg  # noqa: E402

try:
    import openpyxl
except ImportError:                       # 설치가 막힌 서버: .csv(UTF-8)만 받는다
    openpyxl = None

IMPORT_MAX_BYTES = 1024 * 1024
IMPORT_MAX_ROWS = 500
IMPORT_COLUMNS = [("code", "장비 코드"), ("type", "장비 종류 코드"), ("status", "초기 상태"),
                  ("name", "이름"), ("location", "위치"), ("installed", "설치일")]
IMPORT_REQUIRED = ("code", "type", "name", "location", "installed")
IMPORT_STATUS = {"": "IDLE", "대기": "IDLE", "대기중": "IDLE", "IDLE": "IDLE", "고장": "DOWN", "DOWN": "DOWN"}
IMPORT_SAMPLE = "SAMPLE-"                 # 양식의 예시 행 (지우지 않고 올리면 오류로 알린다)
IMPORT_REASON = "일괄 등록 초기 상태: 고장"


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, _date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def parse_equipment_file(filename, data):
    """업로드 파일(.xlsx / .csv UTF-8) → [{"row": 파일의 행 번호, code, type, status, name, location, installed}]
    파일 단위 문제(크기·형식·제목 행·행 수)는 ValidationError."""
    if len(data) > IMPORT_MAX_BYTES:
        raise ValidationError(f"파일이 1MB를 넘습니다({len(data) / 1048576:.1f}MB). 행을 나눠 여러 파일로 올려 주세요.")
    ext = (filename or "").rsplit(".", 1)[-1].lower()
    wb = None
    if ext == "xlsx":
        if openpyxl is None:
            raise ValidationError("이 서버에서는 .xlsx를 읽을 수 없습니다. 엑셀에서 'CSV UTF-8'로 저장해 올려 주세요.")
        try:
            wb = openpyxl.load_workbook(_io.BytesIO(data), read_only=True, data_only=True)
            it = wb.worksheets[0].iter_rows(values_only=True)
        except Exception:
            raise ValidationError("엑셀 파일을 읽을 수 없습니다. [양식 내려받기]로 받은 파일에 입력해 올려 주세요.")
    elif ext == "csv":
        try:
            it = _csv.reader(_io.StringIO(data.decode("utf-8-sig")))
        except UnicodeDecodeError:
            raise ValidationError("CSV를 UTF-8로 읽을 수 없습니다. 엑셀에서 'CSV UTF-8(쉼표로 분리)' 형식으로 저장해 주세요.")
    else:
        raise ValidationError("엑셀(.xlsx) 또는 CSV(.csv) 파일만 올릴 수 있습니다.")
    try:
        header = next(it, None)
        if header is None:
            raise ValidationError("빈 파일입니다. [양식 내려받기]로 받은 파일에 장비를 적어 올려 주세요.")
        norm = lambda s: _re.sub(r"\s+", "", _cell(s))           # noqa: E731
        idx = {}
        for i, h in enumerate(header):
            for key, text in IMPORT_COLUMNS:
                if norm(h) == norm(text) and key not in idx:
                    idx[key] = i
        missing = [text for key, text in IMPORT_COLUMNS if key not in idx]
        if missing:
            raise ValidationError(f"첫 행(제목)에 {', '.join(missing)} 열이 없습니다. [양식 내려받기]로 받은 파일을 쓰세요.")
        rows = []
        for n, rec in enumerate(it, start=2):
            if n > IMPORT_MAX_ROWS * 4 + 1 and not rows:            # 서식만 있는 빈 줄이 아주 많은 파일
                break
            vals = {k: _cell(rec[i]) if i < len(rec) else "" for k, i in idx.items()}
            if not any(vals.values()):
                continue
            if len(rows) >= IMPORT_MAX_ROWS:
                raise ValidationError(f"장비 행이 {IMPORT_MAX_ROWS}개를 넘습니다. {IMPORT_MAX_ROWS}행씩 나눠서 올려 주세요.")
            rows.append({"row": n, **vals})
    finally:
        if wb is not None:
            wb.close()
    if not rows:
        raise ValidationError("등록할 장비 행이 없습니다. 제목 아래 둘째 행부터 장비를 적어 주세요.")
    return rows


def _import_date(s):
    m = _re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s or "")
    try:
        return _date(int(m[1]), int(m[2]), int(m[3])) if m else None
    except ValueError:
        return None


def preview_equipment_import(conn, user, rows):
    """QRY-43, 52 — 행마다 확인 결과(errors: 사람 말 문장 목록)를 붙여 돌려준다. DB는 바꾸지 않는다."""
    require_role(user, "ADMIN")
    types = [t["type_code"] for t in list_equipment_types(conn)]
    codes = [r.get("code", "") for r in rows if r.get("code")]
    existing = {r[0] for r in _rows(conn, "QRY-52", (codes,))}
    seen = _Counter(codes)
    out = []
    for r in rows:
        r = {k: str(r.get(k, "") or "").strip() for k, _ in IMPORT_COLUMNS} | {"row": int(r.get("row", 0))}
        r["type"] = r["type"].upper()
        errs = []
        blank = [text for key, text in IMPORT_COLUMNS if key in IMPORT_REQUIRED and not r[key]]
        if blank:
            errs.append(f"빈 칸이 있습니다({', '.join(blank)})")
        code = r["code"]
        if code:
            if code.upper().startswith(IMPORT_SAMPLE):
                errs.append("양식의 예시 행입니다. 지우고 다시 올려 주세요")
            if len(code) > 20:
                errs.append("장비 코드는 20자 이하여야 합니다")
            if code in existing:
                errs.append("이미 있는 장비 코드입니다")
            if seen[code] > 1:
                others = ", ".join(str(x["row"]) for x in rows if x.get("code") == code and int(x.get("row", 0)) != r["row"])
                errs.append(f"파일 안에서 같은 코드가 두 번 나옵니다({others}행과 같음)")
        if r["type"] and r["type"] not in types:
            errs.append(f"없는 장비 종류입니다({', '.join(types)} 중에서 고르세요)")
        r["status_code"] = IMPORT_STATUS.get(r["status"].upper())
        if r["status_code"] is None:
            errs.append("허용되지 않는 상태입니다(비워 두거나 대기·고장 중에서 고르세요)")
        if len(r["name"]) > 100:
            errs.append("이름은 100자 이하여야 합니다")
        if len(r["location"]) > 30:
            errs.append("위치는 30자 이하여야 합니다")
        if r["installed"] and _import_date(r["installed"]) is None:
            errs.append("설치일 형식이 올바르지 않습니다(예: 2026-12-18)")
        r["errors"] = errs
        out.append(r)
    return out


def _import_row_error(r, e):
    """등록 중 DB 제약에 걸린 행 → 몇 행·어떤 코드 때문인지 알려 주는 오류 (전체 ROLLBACK)"""
    where, after = f"{r['row']}행({r['code']})", "전체를 취소해 아무것도 등록하지 않았습니다. 파일을 다시 올려 미리보기부터 해 주세요."
    code = getattr(e, "sqlstate", "") or ""
    if code == "23505":
        return Conflict(f"{where}: 그 사이 다른 사람이 같은 장비 코드를 등록했습니다. {after}")
    if code == "23503":
        return ValidationError(f"{where}: 장비 종류 {r['type']}을(를) 찾을 수 없습니다. {after}")
    if code == "23514" or code.startswith("22"):
        return ValidationError(f"{where}: 값이 DB 규칙에 맞지 않습니다. {after}")
    return db.translate_error(e)


def import_equipment(conn, user, rows, *, hold=0, fail_at=None):
    """QRY-29, 43, 52, 05 (+ 고장이면 07, 08) — 파일 전체를 트랜잭션 하나로 등록한다.
    미리보기 확인을 다시 하고, 오류 행이 하나라도 있으면 아무것도 하지 않는다.
    등록 중 DB 제약(UNIQUE·FK·CHECK)에 걸리면 전부 ROLLBACK하고 그 행을 알려 준다.
    fail_at="row<N>": 파일 N행을 넣은 직후 강제 오류(시연·시험용). 등록한 장비 목록 반환."""
    require_role(user, "ADMIN")
    checked = preview_equipment_import(conn, user, rows)
    bad = [r for r in checked if r["errors"]]
    if bad:
        where = "; ".join(f"{r['row']}행({r['code'] or '코드 없음'}): {r['errors'][0]}" for r in bad[:3]) + (" 외" if len(bad) > 3 else "")
        raise ValidationError(f"오류가 있는 행이 {len(bad)}개 있어 아무것도 등록하지 않았습니다({where}). 오류를 고친 파일을 다시 올려 주세요.")
    conn.rollback()                                   # 확인용 읽기를 끝내고 등록 트랜잭션을 새로 시작

    def work(cur):
        done = []
        for r in checked:
            try:
                db.execute(cur, Q["QRY-05"], (r["code"], r["type"], r["name"], r["location"], _import_date(r["installed"])))
                eid = cur.fetchone()[0]
                if r["status_code"] == "DOWN":
                    _set_status(cur, user, eid, "IDLE", "DOWN", IMPORT_REASON)
            except _psycopg.Error as e:
                if getattr(e, "sqlstate", None) in db.RETRY_CODES:
                    raise                                 # 교착·잠금 시간 초과는 run_transaction이 재시도
                raise _import_row_error(r, e) from e
            db.demo_fail(f"row{r['row']}", fail_at)
            done.append({k: r[k] for k in ("row", "code", "type", "name", "location", "installed", "status_code")})
        db.demo_hold(hold)
        return done

    return db.run_transaction(conn, work)


def _import_sheet_rows(rows, with_errors):
    head = [text for _, text in IMPORT_COLUMNS] + (["오류 이유"] if with_errors else [])
    body = [[r.get(k, "") for k, _ in IMPORT_COLUMNS] + (["; ".join(r.get("errors", []))] if with_errors else []) for r in rows]
    return head, body


IMPORT_EXAMPLES = [{"code": "SAMPLE-01", "type": "ETCH", "status": "", "name": "예시 식각 장비 (이 행은 지우세요)",
                    "location": "FAB1-BAY1", "installed": "2026-12-01"},
                   {"code": "SAMPLE-02", "type": "CVD", "status": "고장", "name": "예시 증착 장비 (이 행은 지우세요)",
                    "location": "FAB1-BAY2", "installed": "2026-11-15"}]


def equipment_import_file(kind, rows=None, with_errors=False, types=()):
    """양식(rows=None: 제목 + 예시 2행) 또는 오류 행 파일을 만든다. kind = 'xlsx' | 'csv'. (bytes, mimetype)"""
    head, body = _import_sheet_rows(IMPORT_EXAMPLES if rows is None else rows, with_errors)
    if kind == "csv" or openpyxl is None:
        buf = _io.StringIO()
        w = _csv.writer(buf)
        w.writerow(head)
        w.writerows([[("'" + str(v) if str(v)[:1] in ("=", "+", "-", "@") else v) for v in row] for row in body])   # 수식 주입 방지
        return ("\ufeff" + buf.getvalue()).encode("utf-8"), "text/csv"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "장비"
    ws.append(head)
    for row in body:
        ws.append(row)
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.data_type = "s"                             # 모든 값을 글자로 (=로 시작해도 수식이 아님)
    for col, width in zip("ABCDEFG", (14, 16, 12, 34, 14, 13, 60)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"
    info = wb.create_sheet("안내")
    for line in ("첫 시트(장비)의 둘째 행부터 장비를 한 줄에 한 대씩 적습니다. 예시 행(SAMPLE-)은 지우세요.",
                 "필수: 장비 코드(20자 이하, 겹치면 안 됨), 장비 종류 코드, 이름, 위치(30자 이하), 설치일(YYYY-MM-DD)",
                 "초기 상태: 비우면 대기. 대기 또는 고장만 쓸 수 있습니다.",
                 "장비 종류 코드: " + ", ".join(types),
                 f"한 파일에 최대 {IMPORT_MAX_ROWS}행, 1MB. 한 행이라도 오류가 있으면 아무것도 등록되지 않습니다."):
        info.append([line])
    info.column_dimensions["A"].width = 100
    buf = _io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# ------------------------------------------- 2차 개선: 첫 화면·현황판·시간표 (읽기 전용) ----
def _visible_name(user, owner_id, name):
    """다른 사람 이름은 ADMIN에게만 (본인 것은 본인에게 보임) — 일정 막대와 같은 규칙"""
    return name if user["role"] == "ADMIN" or owner_id == user["user_id"] else None


def preview_maintenance_cancel(conn, user, code, start, hours):
    """QRY-44, 53 — 유지보수를 [start, start+hours)로 등록·시작하면 자동 취소될 예약(가동 기록 없음)과
    등록을 막는 예약(가동 기록 있음). start=None이면 지금(즉시 시작). DB는 바꾸지 않는다."""
    require_role(user, "ENGINEER", "ADMIN")
    _check_hours(hours)
    get_equipment(conn, code)
    lo = start or _now()
    hi = lo + timedelta(hours=hours)
    rows = _dicts(conn, "QRY-53", (code, lo, hi))
    item = lambda r: {"id": r["reservation_id"], "status": r["status"],          # noqa: E731
                      "start": fmt(r["start_at"]), "end": fmt(r["end_at"])}
    return {"start": fmt(lo), "end": fmt(hi),
            "cancel": [item(r) for r in rows if not r["has_log"]],
            "blocked": [item(r) for r in rows if r["has_log"]]}


def get_equipment_board(conn, user, type_code=None):
    """QRY-54 — 장비 현황판. 지금 사용자·다음 예약자 이름은 _visible_name 규칙으로 가린다."""
    out = []
    for r in _dicts(conn, "QRY-54", (type_code,)):
        r["current_mine"] = r["current_user_id"] is not None and r["current_user_id"] == user["user_id"]
        r["current_user_name"] = _visible_name(user, r["current_user_id"], r["current_user_name"])
        r["next_mine"] = r["next_user_id"] == user["user_id"]
        out.append(r)
    return out


def get_timetable(conn, user, day, type_code=None):
    """QRY-54, 55, 50 — 하루(08~22시 표시, 조회는 그날 00:00~24:00) 장비별 일정과 신청 가능 여부.
    [{"equipment": 현황판 행, "qualified": 오늘 유효한 자격 여부, "items": [일정]}]"""
    lo = datetime(day.year, day.month, day.day)
    items = {}
    for r in _dicts(conn, "QRY-55", (type_code, lo, lo + timedelta(days=1))):
        items.setdefault(r["equipment_code"], []).append({
            "kind": r["kind"], "id": r["item_id"], "status": r["status"],
            "label": SCHEDULE_LABEL.get(r["status"], r["status"]),
            "start": r["start_at"].astimezone(KST).replace(tzinfo=None),
            "end": r["end_at"].astimezone(KST).replace(tzinfo=None) if r["end_at"] else None,
            "mine": r["owner_id"] == user["user_id"], "who": _visible_name(user, r["owner_id"], r["owner_name"])})
    ok = {e["equipment_code"] for e in list_reservable_equipment(conn, user)}
    return [{"equipment": e, "qualified": e["equipment_code"] in ok, "items": items.get(e["equipment_code"], [])}
            for e in get_equipment_board(conn, user, type_code)]
