"""CLI: 통계 (ADMIN). 업무 로직은 services.py."""
import db
import services


def _period(args):
    lo, to = db.parse_date(args.from_, "--from"), db.parse_date(args.to, "--to")
    if to < lo:
        raise db.ValidationError("--to는 --from보다 빠를 수 없습니다")
    return lo, to


def get_usage_statistics(conn, user, args):
    lo, to = _period(args)
    rows = services.get_usage_statistics(conn, user, lo, to)
    print(f"장비별 가동 통계 {lo} ~ {to}")
    db.print_table(["장비", "종류", "가동 횟수", "웨이퍼", "가동(h)", "유지보수(h)", "가동률(%)"],
                   [r.values() for r in rows])
    print(f"{len(rows)}대")


def get_monthly_type_statistics(conn, user, args):
    lo, to = _period(args)
    rows = services.get_monthly_type_statistics(conn, user, lo, to)
    print(f"월별·종류별 사용 통계 {lo} ~ {to}")
    db.print_table(["월", "종류", "가동 횟수", "웨이퍼", "가동(h)", "중단 횟수"], [r.values() for r in rows])
    print(f"{len(rows)}행")
