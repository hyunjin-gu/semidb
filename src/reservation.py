"""CLI: 예약 신청·승인/반려·취소·조회. 업무 로직은 services.py."""
from datetime import date, timedelta

import db
import services
from services import fmt


def create_reservation(conn, user, args):
    start, end = db.parse_dt(args.from_, "--from"), db.parse_dt(args.to, "--to")
    rid, status = services.create_reservation(conn, user, args.code, start, end, args.purpose,
                                              hold=args.hold, fail_at=args.fail_at)
    print(f"[OK] 예약 신청: #{rid} {args.code} {fmt(start)} ~ {fmt(end)} ({status})")


def review_reservation(conn, user, args):
    """approve / reject"""
    if args.action == "approve":
        services.approve_reservation(conn, user, args.id, hold=args.hold, fail_at=args.fail_at)
        print(f"[OK] 예약 #{args.id} 승인")
    else:
        services.reject_reservation(conn, user, args.id, args.reason, hold=args.hold, fail_at=args.fail_at)
        print(f"[OK] 예약 #{args.id} 반려 (사유: {args.reason})")


def cancel_reservation(conn, user, args):
    services.cancel_reservation(conn, user, args.id, args.reason, hold=args.hold, fail_at=args.fail_at)
    print(f"[OK] 예약 #{args.id} 취소 (사유: {args.reason})")


def list_reservations(conn, user, args):
    lo = db.parse_date(args.from_, "--from") if args.from_ else date(2000, 1, 1)
    hi = (db.parse_date(args.to, "--to") if args.to else date(2099, 12, 31)) + timedelta(days=1)
    page = max(args.page, 1)
    rows = services.list_reservations(conn, args.equip, user["user_id"] if args.mine else None,
                                      args.status.upper() if args.status else None, lo, hi, page)
    db.print_table(["ID", "장비", "로그인", "이름", "시작", "종료", "상태", "목적", "처리자"],
                   [(i, c, l, n, fmt(s), fmt(e), st, p, a) for i, c, l, n, s, e, st, p, a in rows])
    print(f"{page} 페이지 — {len(rows)}건 (페이지당 {db.PAGE_SIZE}건)")
