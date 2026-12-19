"""CLI: 가동 시작·종료, 사용 이력. 업무 로직은 services.py."""
import db
import services
from services import fmt


def start_operation(conn, user, args):
    op_id, started = services.start_operation(conn, user, args.id, hold=args.hold, fail_at=args.fail_at)
    print(f"[OK] 가동 시작: 예약 #{args.id} (가동 #{op_id}, {fmt(started)}) 장비 RUNNING")


def end_operation(conn, user, args):
    if args.wafers < 0:
        raise db.ValidationError("--wafers는 0 이상이어야 합니다")
    op_id, started, ended = services.end_operation(conn, user, args.id, args.wafers, args.result, args.note,
                                                   hold=args.hold, fail_at=args.fail_at)
    hours = (ended - started).total_seconds() / 3600
    print(f"[OK] 가동 종료: 예약 #{args.id} (가동 #{op_id}, {hours:.2f}시간, 웨이퍼 {args.wafers}, {args.result}) 장비 IDLE")


def get_usage_history(conn, user, args):
    rows = services.get_usage_history(conn, args.equip, user["login_id"] if args.mine else args.user, args.limit)
    db.print_table(["가동ID", "장비", "로그인", "이름", "시작", "종료", "시간(h)", "웨이퍼", "결과"], [
        (i, c, l, n, fmt(s), fmt(e) if e else "가동 중", h, w, r)
        for i, c, l, n, s, e, h, w, r in (x.values() for x in rows)])
    print(f"{len(rows)}건")
