"""CLI 진입점: python app.py <그룹> <동작> ..."""
import argparse
import importlib
import sys

import auth
import db

E, A, O = "ENGINEER", "ADMIN", "OPERATOR"

# (그룹, 동작): (모듈, 함수, 허용 역할(빈 튜플=로그인만), 쓰기 여부)
COMMANDS = {
    ("equip", "list"):           ("equipment", "search_equipment", (), False),
    ("equip", "available"):      ("equipment", "find_available_equipment", (), False),
    ("equip", "add"):            ("equipment", "register_equipment", (A,), True),
    ("equip", "set-status"):     ("equipment", "change_equipment_status", (E, A), True),
    ("qual", "grant"):           ("qualification", "grant_qualification", (A,), True),
    ("qual", "list"):            ("qualification", "list_qualifications", (), False),
    ("reserve", "create"):       ("reservation", "create_reservation", (), True),
    ("reserve", "approve"):      ("reservation", "review_reservation", (A,), True),
    ("reserve", "reject"):       ("reservation", "review_reservation", (A,), True),
    ("reserve", "cancel"):       ("reservation", "cancel_reservation", (), True),
    ("reserve", "list"):         ("reservation", "list_reservations", (), False),
    ("op", "start"):             ("operation", "start_operation", (), True),
    ("op", "end"):               ("operation", "end_operation", (), True),
    ("op", "history"):           ("operation", "get_usage_history", (), False),
    ("maint", "start"):          ("maintenance", "start_maintenance", (E,), True),
    ("maint", "schedule"):       ("maintenance", "schedule_maintenance", (E,), True),
    ("maint", "begin"):          ("maintenance", "begin_maintenance", (E,), True),
    ("maint", "cancel"):         ("maintenance", "cancel_scheduled_maintenance", (E,), True),
    ("maint", "done"):           ("maintenance", "complete_maintenance", (E,), True),
    ("maint", "history"):        ("maintenance", "get_maintenance_history", (), False),
    ("maint", "status-history"): ("maintenance", "get_status_history", (), False),
    ("stats", "usage"):          ("report", "get_usage_statistics", (A,), False),
    ("stats", "monthly"):        ("report", "get_monthly_type_statistics", (A,), False),
}


# --fail-at 로 쓸 수 있는 단계명 (각 모듈의 db.demo_fail 호출과 같아야 한다)
FAIL_STEPS = {
    ("equip", "add"):            ("insert",),
    ("equip", "set-status"):     ("lock", "update", "history"),
    ("qual", "grant"):           ("upsert",),
    ("reserve", "create"):       ("lock", "qualification", "check", "insert"),
    ("reserve", "approve"):      ("lock", "check", "update"),
    ("reserve", "reject"):       ("lock", "update"),
    ("reserve", "cancel"):       ("lock", "update"),
    ("op", "start"):             ("lock", "qualification", "log", "history"),
    ("op", "end"):               ("lock", "log", "complete", "history"),
    ("maint", "start"):          ("lock", "insert", "cancel", "history"),
    ("maint", "schedule"):       ("lock", "insert", "cancel"),
    ("maint", "begin"):          ("lock", "update", "cancel", "history"),
    ("maint", "cancel"):         ("lock", "update"),
    ("maint", "done"):           ("lock", "update", "history"),
}


def build_parser():
    p = argparse.ArgumentParser(prog="app.py", description="반도체 제조장비 예약·운영 관리")
    g = p.add_subparsers(dest="group", required=True)

    def grp(name, help_):
        return g.add_parser(name, help=help_).add_subparsers(dest="action", required=True)

    def cmd(sub, name, **kw):
        sp = sub.add_parser(name, **kw)
        if COMMANDS[(sub._prog_prefix.split()[-1], name)][3]:  # 쓰기 명령 공통 시연 옵션
            sp.add_argument("--hold", type=int, default=0, metavar="N",
                            help="잠금 획득 후 COMMIT 전 N초 대기")
            sp.add_argument("--fail-at", dest="fail_at", metavar="STEP",
                            help="해당 단계 직후 예외 발생")
        return sp

    s = grp("equip", "장비")
    x = cmd(s, "list")
    x.add_argument("--type"); x.add_argument("--status"); x.add_argument("--keyword")
    x.add_argument("--sort", choices=["code", "type", "status", "location"], default="code")
    x.add_argument("--page", type=int, default=1)
    x = cmd(s, "available")
    x.add_argument("--from", dest="from_", required=True, metavar="'YYYY-MM-DD HH:MM'")
    x.add_argument("--to", required=True, metavar="'YYYY-MM-DD HH:MM'")
    x.add_argument("--type")
    x = cmd(s, "add")
    x.add_argument("code"); x.add_argument("--type", required=True)
    x.add_argument("--name", required=True); x.add_argument("--location", required=True)
    x.add_argument("--installed", required=True, metavar="YYYY-MM-DD")
    x = cmd(s, "set-status")
    x.add_argument("code"); x.add_argument("status", choices=["IDLE", "DOWN"])
    x.add_argument("--reason", required=True)

    s = grp("qual", "작업 자격")
    x = cmd(s, "grant")
    x.add_argument("login"); x.add_argument("type")
    x.add_argument("--from", dest="from_", required=True, metavar="DATE")
    x.add_argument("--to", required=True, metavar="DATE")
    x = cmd(s, "list")
    x.add_argument("--user", metavar="LOGIN"); x.add_argument("--expiring", type=int, metavar="DAYS")

    s = grp("reserve", "예약")
    x = cmd(s, "create")
    x.add_argument("code")
    x.add_argument("--from", dest="from_", required=True, metavar="'YYYY-MM-DD HH:MM'")
    x.add_argument("--to", required=True, metavar="'YYYY-MM-DD HH:MM'")
    x.add_argument("--purpose", required=True)
    x = cmd(s, "approve"); x.add_argument("id", type=int)
    x = cmd(s, "reject"); x.add_argument("id", type=int); x.add_argument("--reason", required=True)
    x = cmd(s, "cancel"); x.add_argument("id", type=int); x.add_argument("--reason", required=True)
    x = cmd(s, "list")
    x.add_argument("--equip", metavar="CODE"); x.add_argument("--mine", action="store_true")
    x.add_argument("--status"); x.add_argument("--from", dest="from_", metavar="DATE")
    x.add_argument("--to", metavar="DATE"); x.add_argument("--page", type=int, default=1)

    s = grp("op", "가동")
    x = cmd(s, "start"); x.add_argument("id", type=int)
    x = cmd(s, "end"); x.add_argument("id", type=int)
    x.add_argument("--wafers", type=int, required=True)
    x.add_argument("--result", choices=["NORMAL", "ABORTED"], default="NORMAL")
    x.add_argument("--note")
    x = cmd(s, "history")
    m = x.add_mutually_exclusive_group()
    m.add_argument("--equip", metavar="CODE"); m.add_argument("--user", metavar="LOGIN")
    m.add_argument("--mine", action="store_true")
    x.add_argument("--limit", type=int, default=20)

    s = grp("maint", "유지보수")
    x = cmd(s, "start")
    x.add_argument("code"); x.add_argument("--type", required=True, choices=["PM", "REPAIR", "INSPECTION"])
    x.add_argument("--hours", type=float, required=True); x.add_argument("--desc", required=True)
    x = cmd(s, "schedule")
    x.add_argument("code"); x.add_argument("--type", required=True, choices=["PM", "REPAIR", "INSPECTION"])
    x.add_argument("--from", dest="from_", required=True, metavar="'YYYY-MM-DD HH:MM'")
    x.add_argument("--hours", type=float, required=True); x.add_argument("--desc", required=True)
    x = cmd(s, "begin"); x.add_argument("id", type=int)
    x = cmd(s, "cancel"); x.add_argument("id", type=int)
    x = cmd(s, "done"); x.add_argument("id", type=int)
    x = cmd(s, "history"); x.add_argument("code")
    x = cmd(s, "status-history"); x.add_argument("code")
    x.add_argument("--from", dest="from_", required=True, metavar="DATE")
    x.add_argument("--to", required=True, metavar="DATE")

    s = grp("stats", "통계")
    for n in ("usage", "monthly"):
        x = cmd(s, n)
        x.add_argument("--from", dest="from_", required=True, metavar="DATE")
        x.add_argument("--to", required=True, metavar="DATE")
    return p


def resolve(module, func):
    """구현된 함수를 돌려준다. 모듈/함수가 아직 없으면 None."""
    try:
        return getattr(importlib.import_module(module), func, None)
    except ModuleNotFoundError as e:
        if e.name == module:
            return None
        raise


def main(argv=None):
    args = build_parser().parse_args(argv)
    module, func, roles, is_write = COMMANDS[(args.group, args.action)]
    label = f"{args.group} {args.action}"
    steps = FAIL_STEPS.get((args.group, args.action), ())
    if getattr(args, "fail_at", None) and args.fail_at not in steps:   # 모르는 단계명은 조용히 무시되면 안 된다
        print(f"[ERROR] --fail-at {args.fail_at}: '{label}'의 유효한 단계는 {', '.join(steps)} 입니다. 변경 사항 없음(ROLLBACK)")
        return 2
    handler = resolve(module, func)
    if handler is None:
        print(f"[준비 중] {label} ({module}.{func})")
        return 0

    conn = None
    try:
        conn = db.connect()
        user = auth.login(conn)
        auth.require_role(user, *roles)
        handler(conn, user, args)
        return 0
    except db.Abort:
        print("[ABORT] 사용자 중단 — ROLLBACK 완료, 변경 사항 없음")
        return 130
    except KeyboardInterrupt:  # run_transaction 밖(조회·접속 중)
        if conn: conn.rollback()
        print("[ABORT] 사용자 중단 — ROLLBACK 완료, 변경 사항 없음")
        return 130
    except db.AppError as e:
        tail = " 변경 사항 없음(ROLLBACK)" if is_write else ""
        print(f"[ERROR] {e}{tail}")
        return 1
    except Exception as e:
        if conn: conn.rollback()
        tail = " 변경 사항 없음(ROLLBACK)" if is_write else ""
        print(f"[ERROR] {type(e).__name__}: {e}{tail}")
        return 1
    finally:
        if conn: conn.close()


if __name__ == "__main__":
    sys.exit(main())
