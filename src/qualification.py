"""CLI: 작업자 자격 등록·조회. 업무 로직은 services.py."""
import db
import services


def grant_qualification(conn, user, args):
    start, end = db.parse_date(args.from_, "--from"), db.parse_date(args.to, "--to")
    _, tcode, c, e = services.grant_qualification(conn, user, args.login, args.type, start, end,
                                                  hold=args.hold, fail_at=args.fail_at)
    print(f"[OK] 자격 등록: {args.login} / {tcode} / {c} ~ {e}")


def list_qualifications(conn, user, args):
    rows = services.list_qualifications(conn, user, args.user, args.expiring)
    db.print_table(["로그인", "이름", "부서", "장비 종류", "취득일", "만료일", "남은 일수", "상태"],
                   [r.values() for r in rows])
    print(f"{len(rows)}건")
