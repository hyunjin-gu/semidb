"""CLI: 유지보수 시작·예정·완료·이력, 장비 상태 이력. 업무 로직은 services.py."""
import db
import services
from services import fmt


def _check_hours(args):
    if args.hours <= 0:
        raise db.ValidationError("--hours는 0보다 커야 합니다")


def _print_cancelled(ids):
    if ids:
        print(f"     겹친 예약 {len(ids)}건 자동 취소: " + ", ".join(f"#{i}" for i in ids))


def start_maintenance(conn, user, args):
    _check_hours(args)
    m = services.start_maintenance(conn, user, args.code, args.type, args.hours, args.desc,
                                   hold=args.hold, fail_at=args.fail_at)
    print(f"[OK] 유지보수 시작: #{m['id']} {args.code} {m['old_status']} → MAINTENANCE "
          f"({fmt(m['start'])} ~ {fmt(m['planned_end'])} 예정)")
    _print_cancelled(m["cancelled"])


def schedule_maintenance(conn, user, args):
    _check_hours(args)
    m = services.schedule_maintenance(conn, user, args.code, args.type, db.parse_dt(args.from_, "--from"),
                                      args.hours, args.desc, hold=args.hold, fail_at=args.fail_at)
    print(f"[OK] 유지보수 예정 등록: #{m['id']} {args.code} {fmt(m['start'])} ~ {fmt(m['planned_end'])} "
          "(SCHEDULED, 장비 상태 변경 없음)")
    _print_cancelled(m["cancelled"])


def begin_maintenance(conn, user, args):
    m = services.begin_maintenance(conn, user, args.id, hold=args.hold, fail_at=args.fail_at)
    print(f"[OK] 예정 유지보수 시작: #{args.id} {m['old_status']} → MAINTENANCE "
          f"({fmt(m['start'])} ~ {fmt(m['planned_end'])} 예정)")
    _print_cancelled(m["cancelled"])


def cancel_scheduled_maintenance(conn, user, args):
    ps, pe = services.cancel_scheduled_maintenance(conn, user, args.id, hold=args.hold, fail_at=args.fail_at)
    print(f"[OK] 예정 유지보수 취소: #{args.id} ({fmt(ps)} ~ {fmt(pe)}). 이미 취소된 예약은 되살리지 않습니다")


def complete_maintenance(conn, user, args):
    start, end = services.complete_maintenance(conn, user, args.id, hold=args.hold, fail_at=args.fail_at)
    print(f"[OK] 유지보수 완료: #{args.id} ({fmt(start)} ~ {fmt(end)}) 장비 IDLE")


def get_maintenance_history(conn, user, args):
    rows = services.get_maintenance_history(conn, args.code)
    db.print_table(["ID", "유형", "내용", "담당", "계획 시작", "계획 종료", "실제 시작", "실제 종료", "상태"], [
        (i, t, d, n, fmt(ps), fmt(pe), fmt(s) if s else None, fmt(e) if e else None, st)
        for i, t, d, n, ps, pe, s, e, st in (x.values() for x in rows)])
    print(f"{len(rows)}건")


def get_status_history(conn, user, args):
    rows = services.get_status_history(conn, args.code, db.parse_date(args.from_, "--from"),
                                       db.parse_date(args.to, "--to"))
    db.print_table(["변경 시각", "이전", "이후", "변경자", "사유"],
                   [(fmt(t), o, n, u, r) for t, o, n, u, r in (x.values() for x in rows)])
    print(f"{len(rows)}건")
