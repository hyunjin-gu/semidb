"""캡처용 시나리오 데이터 (2차 개선 화면: 첫 화면·현황판·시간표·수리 미리보기).

  .venv/bin/python demo/capture_scenario.py      # 넣기 (먼저 tests/reset.sh 권장)
  tests/reset.sh                                 # 되돌리기 (schema.sql → seed.sql)

- 모든 변경은 services.py 업무 함수를 거친다(잠금·검사·DB 제약 그대로). SQL·비밀번호는 여기 없다.
- 시각은 실행 시각 기준(오늘·내일). 이미 있거나 규칙에 걸리는 단계는 [SKIP]으로 알리고 계속한다.
"""
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))   # 업무 코드는 src/
import db  # noqa: E402
import services  # noqa: E402

SYSTEM = {"user_id": 0, "login_id": "capture-script", "role": "ADMIN"}     # 사용자 목록 조회용(읽기)


def main():
    c = db.connect()
    users = {r["login_id"]: r for r in services.list_users(c, SYSTEM, size=200)["rows"] if r["is_active"]}
    U = lambda login: {k: users[login][k] for k in ("user_id", "login_id", "role", "name")}   # noqa: E731
    admin, eng = U("admin"), U("eng_park")
    now = datetime.now(services.KST).replace(tzinfo=None, second=0, microsecond=0)
    nh = now.replace(minute=0) + timedelta(hours=1)
    tmr = (now + timedelta(days=1)).replace(hour=0, minute=0)
    done = []

    def step(text, f):
        try:
            v = f()
            done.append(text)
            print(f"[OK]   {text}" + (f" → {v}" if v is not None else ""))
            return v
        except (db.AppError, KeyError) as e:
            print(f"[SKIP] {text}: {e}")
            return None

    def reserve(login, code, start, hours, purpose, approve=False):
        rid, _ = services.create_reservation(c, U(login), code, start, start + timedelta(hours=hours), purpose)
        if approve:
            services.approve_reservation(c, admin, rid)
        return f"#{rid}"

    # 작업자 첫 화면: 오늘·내일 내 예약
    step("op_kim 오늘 ETCH-01 대기 예약", lambda: reserve("op_kim", "ETCH-01", nh + timedelta(hours=1), 2, "캡처: 오늘 대기"))
    step("op_kim 내일 ETCH-03 승인 예약", lambda: reserve("op_kim", "ETCH-03", tmr + timedelta(hours=9), 2, "캡처: 내일 승인", True))
    # 현황판·관리자 첫 화면: 지금 가동 중
    def running():
        rid = int(reserve("op_kim", "ETCH-02", now + timedelta(minutes=5), 2, "캡처: 가동 중", True)[1:])
        services.start_operation(c, U("op_kim"), rid)
        return f"#{rid} 가동 시작"
    step("op_kim ETCH-02 가동 중", running)
    # 시간표: 대기·승인 막대, 관리자 승인 대기
    step("op_han 내일 ETCH-01 10:00 승인", lambda: reserve("op_han", "ETCH-01", tmr + timedelta(hours=10), 2, "캡처: 승인", True))
    step("op_han 내일 ETCH-01 14:00 대기", lambda: reserve("op_han", "ETCH-01", tmr + timedelta(hours=14), 3, "캡처: 대기"))
    for login in ("op_lee", "op_jung", "op_cho"):
        for code in ("CVD-01", "PVD-01", "CMP-02", "LITHO-01"):
            if step(f"{login} 내일 {code} 09:00 대기", lambda l=login, k=code: reserve(l, k, tmr + timedelta(hours=9), 3, "캡처: 대기")):
                break
    # 수리 미리보기: 내일 CVD-03 15:00 승인 예약 → 엔지니어가 그 시간 수리를 고르면 "1건 자동 취소"
    for login in ("op_han", "op_lee", "op_jung", "op_cho", "op_kim"):
        if step(f"{login} 내일 CVD-03 15:00 승인(수리 미리보기용)", lambda l=login: reserve(l, "CVD-03", tmr + timedelta(hours=15), 2, "캡처: 수리와 겹침", True)):
            break
    # 엔지니어 첫 화면: 고장 장비, 예정 수리
    for code in ("LITHO-02", "PVD-02", "CMP-02"):
        if step(f"{code} 고장 처리", lambda k=code: services.change_equipment_status(c, eng, k, "DOWN", "캡처: 챔버 압력 이상")):
            break
    step("CMP-01 내일 13:00 예방 정비 예정(3시간)",
         lambda: "#%d" % services.schedule_maintenance(c, eng, "CMP-01", "PM", tmr + timedelta(hours=13), 3, "캡처: 정기 점검")["id"])
    # 곧 만료되는 자격(20일 뒤 만료): op_kim에게 아직 없는 종류
    have = {q["type_name"] for q in services.list_qualifications(c, admin, "op_kim")}
    for t in services.list_equipment_types(c):
        if t["type_name"] not in have:
            today = now.date()
            step(f"op_kim {t['type_code']} 자격(20일 뒤 만료)",
                 lambda tc=t["type_code"]: services.grant_qualification(c, admin, "op_kim", tc, today - timedelta(days=345), today + timedelta(days=20)) and None)
            break
    c.close()
    print(f"\n{len(done)}단계 완료. 되돌리기: tests/reset.sh")


if __name__ == "__main__":
    main()
