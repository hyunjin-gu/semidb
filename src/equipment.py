"""CLI: 장비 조회·등록·상태 변경. 업무 로직은 services.py."""
import db
import services


def search_equipment(conn, user, args):
    res = services.search_equipment(conn, args.type, args.status.upper() if args.status else None,
                                    args.keyword, args.sort, args.page)
    db.print_table(["코드", "종류", "이름", "위치", "상태", "다음 예약"], [
        (*list(r.values())[:5], services.fmt(r["next_reservation"]) if r["next_reservation"] else None)
        for r in res["rows"]])
    print(f"총 {res['total']}건 — {res['page']}/{res['pages']} 페이지")


def find_available_equipment(conn, user, args):
    start, end = db.parse_dt(args.from_, "--from"), db.parse_dt(args.to, "--to")
    rows = services.find_available_equipment(conn, start, end, args.type)
    db.print_table(["코드", "종류", "이름", "위치", "상태"], [r.values() for r in rows])
    print(f"예약 가능 {len(rows)}대")


def register_equipment(conn, user, args):
    installed = db.parse_date(args.installed, "--installed")
    eid = services.register_equipment(conn, user, args.code, args.type, args.name, args.location, installed,
                                      hold=args.hold, fail_at=args.fail_at)
    print(f"[OK] 장비 등록: {args.code} (id={eid}, 종류 {args.type}, 상태 IDLE)")


def change_equipment_status(conn, user, args):
    old = services.change_equipment_status(conn, user, args.code, args.status, args.reason,
                                           hold=args.hold, fail_at=args.fail_at)
    print(f"[OK] {args.code} 상태 변경: {old} → {args.status} (사유: {args.reason})")
