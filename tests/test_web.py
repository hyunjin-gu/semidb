"""웹 화면 시험. 실제로 COMMIT 되므로 끝난 뒤 schema.sql + seed.sql 로 초기화할 것.

  .venv/bin/python tests/test_web.py [--keep]
끝나면 reset.sh 로 시드 상태로 되돌린다(--keep: 되돌리지 않음).
"""
import csv
import io
import os
import re
import subprocess
import sys
import threading
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import db  # noqa: E402
import services  # noqa: E402
import web  # noqa: E402

PW = "pass1234"
results = []
opened = [0, 0, 0]                      # 열림, 현재, 최대
_connect = db.connect


def counting_connect():
    c = _connect()
    opened[0] += 1
    opened[1] += 1
    opened[2] = max(opened[2], opened[1])
    close = c.close
    def closing():
        opened[1] -= 1
        close()
    c.close = closing
    return c


db.connect = counting_connect


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"   -> {str(detail)[:600]}"))


class Browser:
    def __init__(self, login=None, pw=PW):
        self.c = web.app.test_client()
        if login:
            self.post("/login", login_id=login, password=pw)

    def get(self, url):
        r = self.c.get(url, follow_redirects=True)
        self.status, self.html = r.status_code, r.get_data(as_text=True)
        return self.html

    def post(self, url, csrf=True, **form):
        if csrf:
            with self.c.session_transaction() as s:
                token = s.get("csrf")
            if not token:
                self.get("/login")
                with self.c.session_transaction() as s:
                    token = s["csrf"]
            form["csrf_token"] = token
        r = self.c.post(url, data=form, follow_redirects=True)
        self.status, self.html = r.status_code, r.get_data(as_text=True)
        return " / ".join(re.sub(r"\s+", " ", m).strip() for m in
                          re.findall(r'role="alert">(.*?)(?:<button|</div>)', self.html, re.S))


admin, kim, eng, anon = Browser("admin"), Browser("op_kim"), Browser("eng_park"), Browser()

# ---- 로그인·권한·CSRF
check("비로그인 → 로그인 화면", 'name="password"' in anon.get("/equipment"))
check("틀린 비밀번호 거부", "로그인 실패" in Browser().post("/login", login_id="admin", password="x"))
check("SQL 삽입 로그인 거부", "로그인 실패" in Browser().post("/login", login_id="admin' OR '1'='1", password="x"))
check("역할별 메뉴: OPERATOR에 통계 없음", "/stats" not in kim.get("/equipment") and "/stats" in admin.get("/equipment"))
kim.get("/stats")
check("OPERATOR 통계 접근 403", kim.status == 403 and "권한 없음" in kim.html, kim.status)
m = admin.post("/equipment/ETCH-01/edit", csrf=False, name="HACK", location="X")
check("CSRF 토큰 없으면 거부", "만료" in m and "HACK" not in admin.get("/equipment"), m)
m = kim.post("/equipment/ETCH-01/edit", name="HACK", location="X")
check("OPERATOR 장비 수정 거부", "권한 없음" in m and "ROLLBACK" in m, m)
with web.app.test_request_context("/x", method="POST", data={"back": "//evil.com"}):
    check("외부 주소로 되돌아가지 않음", web._back() == "/")

# ---- /equipment
h = admin.get("/equipment?type=ETCH&sort=status")
check("장비 종류 검색", "ETCH-01" in h and "CVD-01</td>" not in h)
check("장비 검색어 + 결과 없음", "조건에 맞는 장비가 없습니다" in admin.get("/equipment?keyword=zzz"))
check("범위를 넘은 쪽·이상한 값에도 표시", "ETCH-01" in admin.get("/equipment?page=99&status=bad&sort=bad"))
code = "WEB-01"
m = admin.post("/equipment/new", code=code, type="ETCH", name="<b>웹장비</b>", location="A", installed="2026-01-01", back="/equipment")
check("장비 등록", "[OK]" in m and "&lt;b&gt;웹장비" in admin.html, m)
m = admin.post("/equipment/new", code=code, type="ETCH", name="다시", location="A", installed="2026-01-01", back="/equipment")
check("중복 코드 거부 + 입력값 유지", "이미 있습니다" in m and "변경 사항 없음(ROLLBACK)" in m and 'value="다시"' in admin.html, m)
check("장비 정보 수정", "[OK]" in admin.post(f"/equipment/{code}/edit", name="새이름", location="B-9", back="/equipment") and "새이름" in admin.html)
check("상태 변경(ENGINEER)", "대기중 → 고장" in eng.post(f"/equipment/{code}/status", status="DOWN", reason="점검"))
check("RUNNING 수동 변경 거부", "[ERROR]" in eng.post(f"/equipment/{code}/status", status="RUNNING", reason="x"))

# 장비 검색: 복합 필터, 정렬 2가지, 2페이지(장비 12대 + 10대 등록 → 22대 > 쪽 크기 20)
for n in range(2, 11):
    admin.post("/equipment/new", code=f"WEB-{n:02d}", type="CVD", name=f"웹장비{n}", location=f"Z-{n:02d}", installed="2026-01-01")
def listed(html):                                  # 표의 장비 코드(중복 제거, 순서 유지)
    return list(dict.fromkeys(re.findall(r'href="/equipment/([A-Z]+-\d+)"', html)))
p1, p2 = listed(admin.get("/equipment?sort=code&page=1")), listed(admin.get("/equipment?sort=code&page=2"))
check("장비 2페이지: 1페이지와 겹치지 않고 합이 전체(22)", p1 and p2 and not set(p1) & set(p2) and len(p1) == 20 and len(p1) + len(p2) == 22, (p1, p2))
check("장비 정렬 code: 코드 오름차순", p1 == sorted(p1), p1)
loc = listed(admin.get("/equipment?sort=location"))
with db.connect() as _c:
    exp = [r[0] for r in _c.execute("SELECT equipment_code FROM equipment ORDER BY location, equipment_code LIMIT 20")]
check("장비 정렬 location: DB 정렬과 같음", loc == exp and loc != p1, (loc, exp))
st = listed(admin.get("/equipment?sort=status"))
with db.connect() as _c:
    exp = [r[0] for r in _c.execute("SELECT equipment_code FROM equipment ORDER BY status, equipment_code LIMIT 20")]
check("장비 정렬 status: DB 정렬과 같음", st == exp, (st, exp))
f = listed(admin.get("/equipment?type=CVD&status=IDLE&keyword=웹장비&sort=location"))
check("장비 종류+상태+검색어 조합", f and all(c.startswith("WEB-") for c in f) and "WEB-01" not in f and "CVD-01" not in f, f)
check("조합에 맞는 것이 없으면 안내", "조건에 맞는 장비가 없습니다" in admin.get("/equipment?type=PVD&keyword=웹장비"))

# ---- /reservations
d = (datetime.now(services.KST) + timedelta(days=9)).strftime("%Y-%m-%d")
form = dict(code="ETCH-01", start=f"{d}T09:00", end=f"{d}T11:00", purpose="웹시험", back="/reservations")
m = kim.post("/reservations/new", **form)
rid = int(re.search(r"#(\d+)", m).group(1)) if "[OK]" in m else 0
check("예약 신청 → 대기(승인 기다림) + 내 예약 바로가기", rid and "승인을 기다리는" in m and "내 예약 보기</a>" in m, m)
m = kim.post("/reservations/new", **form)
check("겹치는 예약 거부(장비·시간 + 다음 할 일) + 입력값 유지", "ETCH-01은" in m and "이미 예약" in m and "다른 시간이나 다른 장비를 골라 주세요" in m and "ROLLBACK" in m and 'value="웹시험"' in kim.html, m)
m = kim.post("/reservations/new", **{**form, "end": f"{d}T23:00"})
check("12시간 초과 거부", "12시간" in m, m)
check("장비 고장이면 거부", "고장 상태라 예약할 수 없습니다" in kim.post("/reservations/new", **{**form, "code": code}))
check("빈 목적 거부", "목적" in kim.post("/reservations/new", **{**form, "purpose": " "}))
check("OPERATOR 승인 거부", "권한 없음" in kim.post(f"/reservations/{rid}/approve"))
check("OPERATOR 전체 목록 403", kim.get("/reservations?scope=all") and kim.status == 403)
check("OPERATOR 목록에는 본인 것만", "op_lee" not in kim.get("/reservations"))
h = admin.get("/reservations?status=PENDING&sort=start_asc")
check("ADMIN 대기 목록에 승인 버튼", f"/reservations/{rid}/approve" in h)
check("승인", f"#{rid}" in (m := admin.post(f"/reservations/{rid}/approve", back="/reservations?status=PENDING")) and "승인했습니다" in m)
check("두 번째 승인 거부", "대기 중인 예약만" in admin.post(f"/reservations/{rid}/approve"))
check("남의 예약 취소 거부", "취소할 수 없습니다" in Browser("op_lee").post(f"/reservations/{rid}/cancel", reason="x"))
check("본인 취소", "[OK]" in kim.post(f"/reservations/{rid}/cancel", reason="일정 변경"))
m = kim.post("/reservations/new", **form)
rid2 = int(re.search(r"#(\d+)", m).group(1))
check("취소한 시간에 다시 신청 → 반려", "반려" in admin.post(f"/reservations/{rid2}/reject", reason="사유"), m)
h = admin.get("/reservations?code=ETCH-01&status=COMPLETED&from=2026-10-01&to=2026-10-31&sort=start_asc&page=2")
check("복합 검색 + 페이지", 'aria-current="page">2<' in h and "ETCH-02</td>" not in h and "from=2026-10-01" in h)
check("기간 역전 오류", admin.get("/reservations?from=2026-10-02&to=2026-10-01") and admin.status == 400)

# ---- /stats
h = admin.get("/stats?from=2026-10-01&to=2026-11-30&type=ETCH")
check("통계: 종류 필터·그래프 자료", "ETCH-01" in h and "PVD-01" not in h and "2026-10" in h)
h = admin.get("/stats/usage.csv?from=2026-10-01&to=2026-11-30")
cli = services.get_usage_statistics(c := db.connect(), {"login_id": "t", "role": "ADMIN"},
                                    datetime(2026, 10, 1).date(), datetime(2026, 11, 30).date())
c.close()
check("CSV = 업무 함수 결과", h.startswith("\ufeff장비") and len(h.strip().splitlines()) == len(cli) + 1
      and f"{cli[0]['equipment_code']},{cli[0]['type_name']},{cli[0]['runs']}" in h.splitlines()[1], h[:200])


PSQL = ["psql",
        "-X", "-q", "--csv", "-v", "ON_ERROR_STOP=1"]
QSQL = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sql", "queries.sql"), encoding="utf-8").read()


def psql_qry(qid, lo, hi):
    """queries.sql의 QRY를 그대로 psql로 실행(PREPARE/EXECUTE). 기간은 [lo, hi+1일)."""
    body = re.search(rf"-- @{qid}[^\n]*\n(.*?)(?=\n-- @QRY-|\Z)", QSQL, re.S).group(1).strip().rstrip(";")
    hi1 = (datetime.strptime(hi, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
    sql = f"PREPARE q AS {body};\nEXECUTE q('{lo}', '{hi1}');"
    out = subprocess.run(PSQL, input=sql, capture_output=True, text=True, env={**db.pg_env(), "PGOPTIONS": "-c timezone=Asia/Seoul"})
    assert out.returncode == 0, out.stderr
    return list(csv.reader(io.StringIO(out.stdout)))[1:]


def web_csv(kind, lo, hi, typ=""):
    h = admin.get(f"/stats/{kind}.csv?from={lo}&to={hi}" + (f"&type={typ}" if typ else ""))
    return list(csv.reader(io.StringIO(h.lstrip("\ufeff"))))[1:]


def norm(rows):                                   # 비교용: 값을 문자열로, 숫자는 소수 표기 통일
    return [[(f"{float(v):.1f}" if re.fullmatch(r"-?\d+\.\d+", v) else v) for v in r] for r in rows]


for lo, hi in (("2026-10-01", "2026-10-31"), ("2026-10-01", "2026-12-15"), ("2026-07-01", "2026-09-30")):
    check(f"통계 QRY-27 웹 = psql ({lo}~{hi})", norm(web_csv("usage", lo, hi)) == norm(psql_qry("QRY-27", lo, hi)))
    check(f"통계 QRY-28 웹 = psql ({lo}~{hi})", norm(web_csv("monthly", lo, hi)) == norm(psql_qry("QRY-28", lo, hi)))
a, b = web_csv("usage", "2026-10-01", "2026-10-31"), web_csv("usage", "2026-10-01", "2026-12-15")
check("통계: 기간을 바꾸면 결과가 달라짐", a != b and sum(int(r[2]) for r in b) > sum(int(r[2]) for r in a), (sum(int(r[2]) for r in a), sum(int(r[2]) for r in b)))
ma, mb = web_csv("monthly", "2026-10-01", "2026-10-31"), web_csv("monthly", "2026-10-01", "2026-12-15")
check("통계: 월별 표 월 수가 기간에 따라 달라짐", {r[0] for r in ma} == {"2026-10"} and len({r[0] for r in mb}) > 1, ({r[0] for r in ma}, {r[0] for r in mb}))
tw = web_csv("usage", "2026-10-01", "2026-12-15", "ETCH")
check("통계: 종류 필터 = 전체 표의 ETCH 행", tw == [r for r in b if r[1] == tw[0][1]] and tw and len(tw) < len(b))
check("통계 기간이 없는 날짜면 오류", admin.get("/stats?from=2026-13-01") and admin.status == 400)

# ---- /equipment/<code>
h = kim.get("/equipment/CVD-02")
check("장비 상세: 유지보수 이력·상태 이력", "유지보수 이력" in h and "IN_PROGRESS" in h and "상태 변경 이력" in h)
check("없는 장비 상세 400", "없는 장비" in kim.get("/equipment/NOPE") and kim.status == 400)

# ---- /operations (지금 시작 가능한 예약을 만들려면 시작이 현재 이후여야 하므로 5분 뒤로 잡는다)
now = datetime.now(services.KST)
s1 = (now + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M")
e1 = (now + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
m = kim.post("/reservations/new", code="ETCH-02", start=s1, end=e1, purpose="가동시험")
r3 = int(re.search(r"#(\d+)", m).group(1)) if "[OK]" in m else 0
check("승인 전 가동 거부", r3 and "승인된 예약만" in kim.post(f"/operations/{r3}/start", back="/operations"), m)
admin.post(f"/reservations/{r3}/approve")
check("남의 예약 가동 거부", "본인 예약이 아닙니다" in Browser("op_lee").post(f"/operations/{r3}/start"))
m = kim.post(f"/operations/{r3}/start", back="/operations")
check("가동 시작 → 종료 폼 표시", "[OK]" in m and f"/operations/{r3}/end" in kim.html, m)
check("가동 중 유지보수 시작 거부", "가동중이라" in eng.post("/maintenance/new", mode="now", code="ETCH-02", type="PM", hours="1", desc="d"))
check("가동 중 예약 취소 거부", "취소할 수 없습니다" in kim.post(f"/reservations/{r3}/cancel", reason="x"))
check("음수·문자 웨이퍼 거부", "0 이상" in kim.post(f"/operations/{r3}/end", wafers="-1", result="NORMAL")
      and "숫자" in kim.post(f"/operations/{r3}/end", wafers="abc", result="NORMAL"))
check("잘못된 결과값 거부", "정상 또는 중단" in kim.post(f"/operations/{r3}/end", wafers="1", result="BAD"))
check("가동 종료", "웨이퍼 25" in kim.post(f"/operations/{r3}/end", wafers="25", result="NORMAL", back="/operations"))
check("두 번 종료 거부", "진행 중인 가동 기록이 없습니다" in kim.post(f"/operations/{r3}/end", wafers="1", result="NORMAL"))
check("가동 이력 검색·페이지", "ETCH-02" in kim.get("/operations?scope=mine&code=ETCH-02") and 'aria-current="page">2<' in admin.get("/operations?page=2") and "21–40" in admin.html)

# ---- /maintenance
m = kim.post("/reservations/new", **form)
r4 = int(re.search(r"#(\d+)", m).group(1))
mt = dict(mode="plan", code="ETCH-01", type="PM", hours="2", desc="웹 점검", start=f"{d}T10:00", back="/maintenance")
check("ADMIN·OPERATOR 유지보수 등록 거부", all("권한 없음" in b.post("/maintenance/new", **mt) for b in (admin, kim)))
m = eng.post("/maintenance/new", **mt)
mid = int(re.search(r"#(\d+)", m).group(1)) if "[OK]" in m else 0
check("예정 등록 + 겹친 예약 자동 취소", mid and f"자동 취소: #{r4}" in m, m)
check("예정 구간 예약 거부", "유지보수" in kim.post("/reservations/new", **form))
check("예정끼리 겹침 거부 + 입력값 유지", "겹칩니다" in eng.post("/maintenance/new", **mt) and 'value="웹 점검"' in eng.html)
check("잘못된 시간 거부", all("[ERROR]" in eng.post("/maintenance/new", **{**mt, "hours": x}) for x in ("0", "nan", "inf", "1e300", "x")))
check("예정 시작", "대기중 → 수리중" in eng.post(f"/maintenance/{mid}/begin", back="/maintenance"), eng.html[-300:])
check("진행 중 취소 거부", "예정 상태가 아니라" in eng.post(f"/maintenance/{mid}/cancel"))
check("완료", "[OK]" in eng.post(f"/maintenance/{mid}/done"))
m = eng.post("/maintenance/new", **{**mt, "code": "CMP-02"})
check("예정 취소", "[OK]" in eng.post(f"/maintenance/{re.search(r'#(\d+)', m).group(1)}/cancel"), m)
check("즉시 시작", "[OK]" in eng.post("/maintenance/new", **{**mt, "mode": "now", "code": "CMP-02"}))
check("상태 필터", "CMP-02</td>" in kim.get("/maintenance?status=IN_PROGRESS") and "완료</span>" not in kim.html)

# ---- /qualifications, /users
check("OPERATOR는 본인 자격만", "op_lee" not in kim.get("/qualifications") and kim.get("/qualifications?login=op_lee") and kim.status == 403)
q = dict(login="op_kim", type="ETCH", start="2040-01-01", end="2041-01-01", back="/qualifications")
check("자격 등록", "[OK]" in admin.post("/qualifications/new", **q) and "2041-01-01" in admin.html)
check("자격 기간 겹침 거부", "겹칩니다" in admin.post("/qualifications/new", **{**q, "start": "2040-06-01"}))
check("OPERATOR 자격 등록 거부", "권한 없음" in kim.post("/qualifications/new", **q))
check("만료 예정 조회", admin.get("/qualifications?expiring=30") and admin.status == 200)
check("사용자 화면은 ADMIN만", eng.get("/users") and eng.status == 403)
check("사용자 검색", "op_lee" in admin.get("/users?keyword=op_l") and "op_kim" not in admin.html)
check("본인 비활성화 거부", "본인 계정" in admin.post("/users/admin/deactivate"))
lee = Browser("op_lee")
check("비활성화", "[OK]" in admin.post("/users/op_lee/deactivate", back="/users") and "비활성</span>" in admin.html)
check("비활성 사용자: 열린 세션 차단 + 로그인 거부", 'name="password"' in lee.get("/equipment")
      and "로그인 실패" in lee.post("/login", login_id="op_lee", password=PW))
check("이미 비활성이면 거부", "이미 비활성" in admin.post("/users/op_lee/deactivate"))
check("없는 주소 404", "없는 화면" in admin.get("/nope") and admin.status == 404)

# ---- 1차 개선(화면): 페이지 넘김 공통 부품 · 번호 보정 · 필터 유지 · 정렬 · 오류 문구 · 신청 양식
import html as _html  # noqa: E402
from urllib.parse import parse_qs, urlsplit  # noqa: E402
import web_messages as wm  # noqa: E402


def cur_page(h):
    x = re.search(r'aria-current="page">(\d+)<', h)
    return int(x.group(1)) if x else None


def count_text(h):
    x = re.search(r'class="count"[^>]*>(.*?)</div>', h, re.S)
    return re.sub(r"<[^>]+>", "", x.group(1)).strip() if x else ""


def pager_nav(h):
    x = re.search(r'<nav class="pager".*?</nav>', h, re.S)
    return x.group(0) if x else ""


def qs(href):
    return {k: v[0] for k, v in parse_qs(urlsplit(_html.unescape(href)).query).items()}


# 쪽 번호 보정: 장비는 지금 22대 (시드 12 + WEB-01~10)
h = admin.get("/equipment?size=10&page=99")
check("쪽 보정: 마지막보다 큼(99) → 마지막 쪽 3", admin.status == 200 and cur_page(h) == 3 and count_text(h) == "총 22건 중 21–22", count_text(h))
for bad in ("0", "-5", "abc", "1.5", ""):
    h = admin.get(f"/equipment?size=10&page={bad}")
    check(f"쪽 보정: page={bad!r} → 1쪽", admin.status == 200 and cur_page(h) == 1 and count_text(h) == "총 22건 중 1–10", count_text(h))
check("잘못된 쪽 크기(7) → 기본 20개", count_text(admin.get("/equipment?size=7")) == "총 22건 중 1–20")
h = admin.get("/reservations?scope=all&size=50&page=999999")
total = int(re.search(r"총 ([\d,]+)건", count_text(h)).group(1).replace(",", ""))
last = -(-total // 50)
check("쪽 보정: 예약 999999쪽 → 마지막 쪽", cur_page(h) == last and count_text(h).endswith(f"{(last - 1) * 50 + 1}–{total}"), (cur_page(h), last, count_text(h)))

# 모양: « 처음 ‹ 이전 … [현재] … 다음 › 마지막 », 끝에서는 비활성, 현재 주변 5개
nav = pager_nav(admin.get("/reservations?scope=all&size=10&page=1"))
check("넘김: 1쪽에서 처음·이전 비활성, 다음·마지막은 링크", nav.count('aria-disabled="true"') == 2 and "첫 페이지" not in nav
      and "다음 페이지" in nav and "마지막 페이지" in nav, nav[:400])
last10 = -(-total // 10)
nav = pager_nav(admin.get(f"/reservations?scope=all&size=10&page={last10}"))
check("넘김: 마지막 쪽에서 다음·마지막 비활성", nav.count('aria-disabled="true"') == 2 and "첫 페이지" in nav and "다음 페이지" not in nav, nav[:400])
nav = pager_nav(admin.get("/reservations?scope=all&size=10&page=50"))
check("넘김: 현재 주변 5개만 (48~52)", re.findall(r">(\d+)</(?:a|span)>", nav) == ["48", "49", "50", "51", "52"], re.findall(r">(\d+)</(?:a|span)>", nav))
check("넘김: 표 바로 아래 가운데 (표 다음에 nav)", re.search(r"</table></div>\s*<nav class=\"pager\"", admin.html) is not None)

# 필터·정렬·개수 유지
flt = {"scope": "all", "code": "ETCH-01", "status": "COMPLETED", "from": "2026-07-01", "to": "2026-12-31",
       "sort": "equipment", "dir": "desc", "size": "10"}
h = admin.get("/reservations?" + "&".join(f"{k}={v}" for k, v in flt.items()) + "&page=2")
hrefs = re.findall(r'href="([^"]+)"', pager_nav(h))
check("필터 유지: 2쪽 + 모든 넘김 링크에 조건이 그대로", cur_page(h) == 2 and hrefs
      and all(qs(x).items() >= flt.items() for x in hrefs), hrefs[:2])
cells = re.findall(r'<td data-label="장비" class="strong">([^<]+)</td>', h)
check("필터 유지: 2쪽 결과도 조건에 맞음", cells == ["ETCH-01"] * 10 and h.count('title="COMPLETED">완료</span>') == 10, cells)
heads = re.findall(r'<a class="sort" href="([^"]+)"', h)
check("정렬 제목 링크: 조건 유지 + 쪽 번호 빠짐(1쪽으로)", heads and all("page" not in qs(x) and qs(x)["code"] == "ETCH-01" and qs(x)["size"] == "10" for x in heads), heads[:2])
size_form = re.search(r'<form method="get" class="size-form">.*?</form>', h, re.S).group(0)
kept = dict(re.findall(r'name="([^"]+)" value="([^"]*)"', size_form))
check("개수 선택: 조건 유지, 쪽 번호는 빠짐(1쪽으로)", kept == {k: v for k, v in flt.items() if k != "size"}, kept)
filt = re.search(r'<form method="get" class="card filters".*?</form>', h, re.S).group(0)
check("검색 양식: 정렬·개수는 숨은 칸으로 유지, 쪽 번호 없음", all(f'name="{k}" value="{flt[k]}"' in filt for k in ("sort", "dir", "size")) and 'name="page"' not in filt)

# 0건: 넘김 숨김 + 필터 초기화
h = admin.get("/equipment?keyword=zzz&size=10")
check("0건: 넘김 숨김 + '조건에 맞는 장비가 없습니다. 필터 초기화'", '<nav class="pager"' not in h and "총 <b>0</b>건" in h
      and re.search(r"조건에 맞는 장비가 없습니다\. <a href=\"/equipment\">필터 초기화</a>", h) is not None)

# 표 제목 정렬: 오름/내림 + 화살표
h = admin.get("/equipment?sort=name&dir=desc&size=50")
with db.connect() as _c:
    exp = [r[0] for r in _c.execute("SELECT equipment_code FROM equipment ORDER BY name DESC, equipment_code")]
check("표 제목 정렬: 이름 내림차순 = DB 정렬", listed(h) == exp, (listed(h)[:5], exp[:5]))
th = re.search(r'<th class="" aria-sort="descending"><a class="sort" href="([^"]+)"[^>]*>이름<span class="arrow" aria-hidden="true">▼</span>', h)
check("표 제목 정렬: 현재 열 ▼ 표시 + 다시 누르면 오름차순", th is not None and qs(th.group(1))["dir"] == "asc")
h = admin.get("/reservations?scope=all&sort=id&dir=asc&size=10")
ids = [int(x) for x in re.findall(r'<td data-label="번호" class="num">(\d+)</td>', h)]
check("예약 번호 오름차순 정렬", ids == sorted(ids) and ids[0] == 1, ids)

# 오류 문구: SQLSTATE → '무엇이 안 됐는지 + 다음에 할 일'
class _Diag:
    def __init__(self, c=None):
        self.constraint_name = c


class _PgErr(Exception):
    def __init__(self, code, c=None):
        super().__init__(code)
        self.sqlstate, self.diag = code, _Diag(c)


for code in ("23P01", "23505", "23503", "23514", "22007", "55P03", "40P01"):
    msg = wm.friendly(_PgErr(code))
    check(f"오류 문구 {code}: 한글 문장 + 다음 할 일", re.search("[가-힣]", msg) and re.search(r"(주세요|하세요)\.$", msg) and code not in msg, msg)
_err = _PgErr("23P01", "ex_reservation_no_overlap")
_t = db.translate_error(_err)
_t.__cause__ = _err                                   # run_transaction: raise translate_error(e) from e
msg = wm.friendly(_t)
check("오류 문구: 동시 신청(예약 EXCLUDE 위반)", msg.startswith("같은 장비·같은 시간에 방금 다른 예약"), msg)
check("오류 문구: 재시도 후 잠금 실패", "몇 초 뒤 다시 눌러 주세요" in wm.friendly(db.LockError("잠금 충돌로 3회 시도 실패 (55P03)")))
e = db.Conflict("예약 #12(2026-12-19 10:00 ~ 2026-12-19 12:00, APPROVED)와 시간이 겹칩니다")
check("오류 문구: 예약 겹침 (장비·시간 포함)", wm.friendly(e, {"code": "ETCH-03"})
      == "ETCH-03은 12/19 10:00~12:00에 이미 예약(#12, 승인)이 있습니다. 다른 시간이나 다른 장비를 골라 주세요.", wm.friendly(e, {"code": "ETCH-03"}))
msg = wm.friendly(db.QualificationError("ETCH 장비 사용 자격이 예약 기간(2026-12-19~2026-12-19) 내내 유효하지 않습니다"))
check("오류 문구: 자격 없음·만료", "자격이 없거나" in msg and msg.endswith("관리자에게 자격 등록을 요청하세요."), msg)
check("조사: 받침에 따라 은/는·을/를", (wm.josa("ETCH-03", "은는"), wm.josa("CVD-02", "은는"), wm.josa("#1602", "을를"), wm.josa("#1601", "을를"))
      == ("ETCH-03은", "CVD-02는", "#1602를", "#1601을"))

# 신청 양식: 유효한 자격 종류의 장비만, 고장·수리중은 보이되 선택 불가, 기본 다음 정각부터 2시간
h = kim.get("/reservations/new")
opts = re.findall(r'<option value="([A-Z]+-\d+)"([^>]*)>', h)
with db.connect() as _c:
    valid = {r[0] for r in _c.execute("SELECT q.type_code FROM operator_qualification q JOIN app_user u USING (user_id) "
                                      "WHERE u.login_id = 'op_kim' AND CURRENT_DATE BETWEEN q.certified_at AND q.expires_at")}
    eqs = {r[0]: (r[1], r[2]) for r in _c.execute("SELECT equipment_code, type_code, status FROM equipment")}
check("신청 양식: 지금 유효한 자격 종류의 장비만", opts and {c for c, _ in opts} == {c for c, (t, _) in eqs.items() if t in valid}, (opts, valid))
check("신청 양식: 고장·수리중은 선택 불가 + 이유", any("disabled" in a for _, a in opts)
      and all(("disabled" in a) == (eqs[c][1] in ("DOWN", "MAINTENANCE")) for c, a in opts) and "고장 수리 전에는 예약할 수 없습니다" in h)
nh = datetime.now(services.KST).replace(minute=0, second=0, microsecond=0, tzinfo=None) + timedelta(hours=1)
check("신청 양식: 기본값 다음 정각부터 2시간, 30분 단위 시각", f'name="start_date" value="{nh:%Y-%m-%d}"' in h
      and f"<option selected>{nh:%H:%M}</option>" in h and f"<option selected>{nh + timedelta(hours=2):%H:%M}</option>" in h
      and h.count("<option >") + h.count("<option selected>") == 96)
d2 = (datetime.now(services.KST) + timedelta(days=11)).strftime("%Y-%m-%d")
m = kim.post("/reservations/new", code="ETCH-01", start_date=d2, start_time="13:00", end_date=d2, end_time="15:30", purpose="분리 입력")
rid5 = int(re.search(r"#(\d+)", m).group(1)) if "[OK]" in m else 0
check("신청 양식: 날짜·시각을 나눠 보내도 신청", rid5 and "13:00~15:30" in m, m)
m = kim.post("/reservations/new", code="ETCH-01", start_date=d2, start_time="", end_date=d2, end_time="15:30", purpose="빈 시각")
check("신청 양식: 시각이 비면 안내 + 양식 화면에 입력값 유지", "시작 시각이 비어 있습니다" in m and 'value="빈 시각"' in kim.html and 'action="/reservations/new"' in kim.html, m)

# 승인 대기: 행마다 [승인](한 번 클릭) [반려](확인 창 + 사유)
h = admin.get("/reservations?scope=pending")
check("승인 대기 탭: [승인]은 바로 실행, [반려]는 확인 창·사유", f'action="/reservations/{rid5}/approve"' in h
      and re.search(rf'data-confirm data-action="/reservations/{rid5}/reject"[^>]*data-reason="반려 사유"', h) is not None
      and f'data-action="/reservations/{rid5}/approve"' not in h and 'title="PENDING">대기</span>' in h)
check("OPERATOR는 승인 대기 탭 403", kim.get("/reservations?scope=pending") and kim.status == 403)
check("상태 배지는 한글", 'title="IDLE">대기중</span>' in admin.get("/equipment") and 'title="DOWN">고장</span>' in admin.html)

# ---- 신청 화면 일정 막대: GET /reservations/schedule?code=&date= (읽기 전용 JSON, QRY-51)
import json as _json  # noqa: E402
d3 = (datetime.now(services.KST) + timedelta(days=12)).strftime("%Y-%m-%d")
han = Browser("op_han")
m = kim.post("/reservations/new", code="ETCH-03", start=f"{d3}T10:00", end=f"{d3}T12:00", purpose="막대-김")
rk = int(re.search(r"#(\d+)", m).group(1)) if "[OK]" in m else 0
m = han.post("/reservations/new", code="ETCH-03", start=f"{d3}T13:00", end=f"{d3}T14:00", purpose="막대-한")
rh = int(re.search(r"#(\d+)", m).group(1)) if "[OK]" in m else 0
admin.post(f"/reservations/{rh}/approve")
m = eng.post("/maintenance/new", mode="plan", code="ETCH-03", type="PM", hours="2", desc="막대-수리", start=f"{d3}T16:00")
mk = int(re.search(r"#(\d+)", m).group(1)) if "[OK]" in m else 0
check("일정 막대 준비: 대기·승인 예약 + 수리 예정", rk and rh and mk, m)


def sched(b, q):
    r = b.c.get("/reservations/schedule?" + q)
    return r.status_code, r.headers.get("Content-Type", ""), r.get_data(as_text=True)


st, ct, body = sched(anon, f"code=ETCH-03&date={d3}")
check("일정 JSON: 로그인 안 하면 401 JSON(화면 이동 없음)", st == 401 and ct.startswith("application/json") and "로그인" in _json.loads(body)["error"], (st, ct))
st, _, body = sched(kim, "code=ETCH-03")
check("일정 JSON: 날짜 없음 → 400 + 안내", st == 400 and "날짜" in _json.loads(body)["error"], body)
st, _, body = sched(kim, f"code=NOPE-9&date={d3}")
check("일정 JSON: 없는 장비 → 400", st == 400 and "없는 장비" in _json.loads(body)["error"], body)
st, _, body = sched(kim, f"code=ETCH-03&date={d3}x")
check("일정 JSON: 잘못된 날짜 → 400", st == 400, body)

lo = datetime.strptime(d3, "%Y-%m-%d")
with db.connect() as _c:
    exp = {(k, i, s_, services.fmt(a).replace(" ", "T"), services.fmt(b).replace(" ", "T") if b else None) for k, i, s_, a, b in _c.execute(
        """SELECT 'reservation', r.reservation_id, r.status, r.start_at, r.end_at
             FROM reservation r JOIN equipment e ON e.equipment_id = r.equipment_id
            WHERE e.equipment_code = 'ETCH-03' AND r.status IN ('PENDING', 'APPROVED')
              AND r.start_at < %s AND r.end_at > %s
           UNION ALL
           SELECT 'maintenance', m.maintenance_id, m.status, coalesce(m.start_at, m.planned_start_at),
                  CASE WHEN m.status = 'IN_PROGRESS' AND m.planned_end_at <= now() THEN NULL ELSE m.planned_end_at END
             FROM maintenance m JOIN equipment e ON e.equipment_id = m.equipment_id
            WHERE e.equipment_code = 'ETCH-03' AND m.status IN ('SCHEDULED', 'IN_PROGRESS')
              AND coalesce(m.start_at, m.planned_start_at) < %s
              AND (m.planned_end_at > %s OR (m.status = 'IN_PROGRESS' AND m.planned_end_at <= now()))""",
        (lo + timedelta(days=2), lo, lo + timedelta(days=2), lo))}
    names = dict(_c.execute("SELECT login_id, name FROM app_user WHERE login_id IN ('op_kim', 'op_han', 'eng_park')").fetchall())
st, ct, body = sched(kim, f"code=ETCH-03&date={d3}")
data = _json.loads(body)
got = {(x["kind"], x["id"], x["status"], x["start"], x["end"]) for x in data["items"]}
check("일정 JSON: 반환 구간 = DB (대기·승인 예약 + 예정·진행 수리)", st == 200 and got == exp
      and {("reservation", rk, "PENDING"), ("reservation", rh, "APPROVED"), ("maintenance", mk, "SCHEDULED")} <= {g_[:3] for g_ in got}, (got, exp))
it = {(x["kind"], x["id"]): x for x in data["items"]}
check("일정 JSON: 시각·상태 문구 (10:00~12:00 승인 대기 / 승인됨 / 수리 예정)",
      it[("reservation", rk)]["start"] == f"{d3}T10:00" and it[("reservation", rk)]["end"] == f"{d3}T12:00"
      and (it[("reservation", rk)]["label"], it[("reservation", rh)]["label"], it[("maintenance", mk)]["label"]) == ("승인 대기", "승인됨", "수리 예정"))
check("일정 JSON: 작업자에게 다른 사람 이름 숨김 (본인 것은 보임)",
      it[("reservation", rk)]["who"] == names["op_kim"] and it[("reservation", rk)]["mine"]
      and it[("reservation", rh)]["who"] is None and it[("maintenance", mk)]["who"] is None
      and names["op_han"] not in body and names["eng_park"] not in body, body[:300])
_, _, body = sched(eng, f"code=ETCH-03&date={d3}")
check("일정 JSON: 엔지니어에게도 다른 사람 이름 숨김", names["op_han"] not in body and names["op_kim"] not in body
      and {x["who"] for x in _json.loads(body)["items"] if x["kind"] == "maintenance" and x["id"] == mk} == {names["eng_park"]})
_, _, body = sched(admin, f"code=ETCH-03&date={d3}")
ai = {(x["kind"], x["id"]): x["who"] for x in _json.loads(body)["items"]}
check("일정 JSON: 관리자는 이름이 보임", (ai[("reservation", rk)], ai[("reservation", rh)], ai[("maintenance", mk)]) == (names["op_kim"], names["op_han"], names["eng_park"]))
_, _, body = sched(kim, f"code=ETCH-03&date={(lo - timedelta(days=3)):%Y-%m-%d}")
check("일정 JSON: 다른 날짜에는 그 일정이 없음", not {(x["kind"], x["id"]) for x in _json.loads(body)["items"]} & set(it))
h = kim.get("/reservations/new?code=ETCH-03")
check("신청 화면: 일정 막대 영역(JS 없으면 숨김) + 범례 + 조회 주소", re.search(r'<section class="card sched" id="schedule" hidden data-url="/reservations/schedule"', h) is not None
      and all(x in h for x in ("대기</li>", "승인</li>", "수리</li>", "비어 있음")) and 'id="conflict" role="alert" hidden' in h)
m = kim.post("/reservations/new", code="ETCH-03", start=f"{d3}T13:00", end=f"{d3}T14:00", purpose="겹침 제출")
check("막대는 안내일 뿐: 겹치는 시간 제출은 서버가 거부", "이미 예약" in m and "ROLLBACK" in m, m)
check("일정 JSON은 읽기 전용(POST 없음)", kim.c.post("/reservations/schedule").status_code in (302, 405))

# ---- 장비 일괄 등록 (엑셀·CSV): 미리보기 → 트랜잭션 하나로 등록
import openpyxl  # noqa: E402
SAMPLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "samples")


def eq_count():
    with db.connect() as _c:
        return _c.execute("SELECT count(*) FROM equipment").fetchone()[0]


def eq_codes(prefix):
    with db.connect() as _c:
        return {r[0]: r[1] for r in _c.execute("SELECT equipment_code, status FROM equipment WHERE equipment_code LIKE %s", (prefix + "%",))}


def upload(b, data, name):
    return b.post("/equipment/import/preview", file=(io.BytesIO(data), name), back="/equipment/import")


def summary(h):
    x = re.search(r'id="import-summary">(.*?)</div>', h, re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", x.group(1))).strip() if x else ""


def rows_field(h):
    return _html.unescape(re.search(r'name="rows" value="([^"]*)"', h).group(1))


def row(code, typ="ETCH", status="", name="일괄 시험", loc="Z-BULK", inst="2026-12-01"):
    return dict(code=code, type=typ, status=status, name=name, location=loc, installed=inst)


def as_file(rows, kind="csv"):
    return services.equipment_import_file(kind, rows)[0]


# 권한: 관리자만
check("일괄 등록: 비로그인 → 로그인 화면", 'name="password"' in anon.get("/equipment/import"))
for who, b_ in (("OPERATOR", kim), ("ENGINEER", eng)):
    b_.get("/equipment/import")
    st1 = b_.status
    m = upload(b_, as_file([row("BULK-X1")]), "a.csv")
    check(f"일괄 등록: {who} 화면·업로드 거부", st1 == 403 and "권한 없음" in m and not eq_codes("BULK-X"), (st1, m))
m = kim.post("/equipment/import/commit", rows=_json.dumps([row("BULK-X2") | {"row": 2}]))
check("일괄 등록: OPERATOR 등록 요청 거부(DB 변화 없음)", "권한 없음" in m and not eq_codes("BULK-X"), m)
m = admin.post("/equipment/import/preview", csrf=False, file=(io.BytesIO(as_file([row("BULK-X3")])), "a.csv"))
check("일괄 등록: CSRF 토큰 없으면 거부", "만료" in m, m)
check("장비 화면에 [엑셀로 일괄 등록] 버튼(관리자만)", 'href="/equipment/import"' in admin.get("/equipment") and 'href="/equipment/import"' not in kim.get("/equipment"))

# 양식 내려받기: 제목 + 예시 2행
r = admin.c.get("/equipment/import/template.xlsx")
ws = openpyxl.load_workbook(io.BytesIO(r.data)).worksheets[0]
vals = [[c or "" for c in rec] for rec in ws.iter_rows(values_only=True)]
check("양식 내려받기(xlsx): 제목 + 예시 2행", r.status_code == 200 and vals[0] == [t for _, t in services.IMPORT_COLUMNS] and len(vals) == 3
      and vals[1][0] == "SAMPLE-01", vals[:3])
check("양식 내려받기(csv)", admin.c.get("/equipment/import/template.csv").data.decode("utf-8-sig").startswith("장비 코드,장비 종류 코드,초기 상태"))
m = upload(admin, r.data, "template.xlsx")
check("양식을 그대로 올리면 예시 행이라고 알림", "예시 행입니다" in admin.html and "오류 <b>2</b>행" in admin.html, summary(admin.html))

# 정상 파일 (docs/samples) → 미리보기에서는 등록 안 됨 → [5대 등록] → 상태·이력
n0 = eq_count()
upload(admin, open(os.path.join(SAMPLES, "equipment_import_ok.xlsx"), "rb").read(), "equipment_import_ok.xlsx")
h = admin.html
check("정상 파일 미리보기: 요약 + [5대 등록] 활성 + 아직 등록 안 됨", summary(h).startswith("총 5행 중 정상 5행, 오류 0행")
      and re.search(r"<button class=\"btn btn-primary\" >5대 등록</button>", h) is not None and eq_count() == n0, summary(h))
m = admin.post("/equipment/import/commit", rows=rows_field(h))
got = eq_codes("")
check("정상 파일 등록: 5대 + 결과 목록 + [장비 현황 보기]", "장비 5대를 등록했습니다" in admin.html and "장비 현황 보기" in admin.html
      and eq_count() == n0 + 5 and all(c in got for c in ("ETCH-04", "CVD-04", "PVD-03", "CMP-03", "LITHO-03")), m)
with db.connect() as _c:
    hist = _c.execute("""SELECT h.old_status, h.new_status, u.login_id, h.reason FROM equipment_status_history h
                         JOIN equipment e USING (equipment_id) JOIN app_user u ON u.user_id = h.changed_by
                         WHERE e.equipment_code = 'CMP-03'""").fetchall()
check("초기 상태 고장: DOWN + 상태 이력(IDLE→DOWN, 처리자, 사유)", got["CMP-03"] == "DOWN" and got["ETCH-04"] == "IDLE"
      and hist == [("IDLE", "DOWN", "admin", services.IMPORT_REASON)], (got.get("CMP-03"), hist))

# 오류 섞인 파일 (docs/samples): 유형별 문구, [등록] 비활성, 강제로 보내도 등록 안 됨
n0 = eq_count()
upload(admin, open(os.path.join(SAMPLES, "equipment_import_errors.csv"), "rb").read(), "equipment_import_errors.csv")
h = admin.html
check("오류 파일 미리보기: 요약", summary(h).startswith("총 7행 중 정상 1행, 오류 6행") and "오류를 고친 파일을 다시 올려 주세요" in summary(h), summary(h))
for msg in ("이미 있는 장비 코드입니다", "없는 장비 종류입니다(CMP, CVD, ETCH, LITHO, PVD 중에서 고르세요)",
            "허용되지 않는 상태입니다", "파일 안에서 같은 코드가 두 번 나옵니다(7행과 같음)", "파일 안에서 같은 코드가 두 번 나옵니다(6행과 같음)",
            "빈 칸이 있습니다(위치)"):
    check(f"오류 문구: {msg[:22]}", msg in h)
check("오류 있으면 [등록] 비활성 + 오류 행 내려받기", re.search(r"<button class=\"btn btn-primary\" disabled>7대 등록</button>", h) is not None
      and 'action="/equipment/import/errors.xlsx"' in h)
m = admin.post("/equipment/import/commit", rows=rows_field(h))
check("오류 행을 강제로 보내도 아무것도 등록 안 됨(정상 행 ETCH-05 포함)", "아무것도 등록하지 않았습니다" in admin.html and eq_count() == n0
      and "ETCH-05" not in eq_codes("ETCH-05"), m)


def raw_post(b, url, **form):
    with b.c.session_transaction() as ss:
        form["csrf_token"] = ss["csrf"]
    return b.c.post(url, data=form)


r = raw_post(admin, "/equipment/import/errors.xlsx", rows=rows_field(h))
ev = [list(rec) for rec in openpyxl.load_workbook(io.BytesIO(r.data)).worksheets[0].iter_rows(values_only=True)]
check("오류 행만 내려받기: 오류 6행 + '오류 이유' 열", r.status_code == 200 and ev[0][-1] == "오류 이유" and len(ev) == 7
      and "ETCH-05" not in [x[0] for x in ev] and ev[1][-1] == "이미 있는 장비 코드입니다", ev[:2])
r = raw_post(admin, "/equipment/import/errors.xlsx", rows=_json.dumps([row("=1+1", typ="BAD", name="=HYPERLINK(\"x\")") | {"row": 2}]))
c0 = openpyxl.load_workbook(io.BytesIO(r.data)).worksheets[0]["A2"]
check("오류 파일: =로 시작하는 값도 수식이 아닌 글자", c0.value == "=1+1" and c0.data_type == "s", (c0.value, c0.data_type))

# 행 수·크기·형식
n0 = eq_count()
upload(admin, as_file([row(f"BULK-{i:03d}") for i in range(500)]), "500.csv")
check("500행은 받음", summary(admin.html).startswith("총 500행 중 정상 500행"), summary(admin.html))
m = upload(admin, as_file([row(f"BULK-{i:03d}") for i in range(501)]), "501.csv")
check("501행은 거부 + 업로드 화면으로", "500개를 넘습니다" in m and 'name="file"' in admin.html and eq_count() == n0, m)
big = as_file([row("BULK-BIG", name="x" * 90)]) + b"," + b"y" * (1024 * 1024)
m = upload(admin, big, "big.csv")
check("1MB 초과 거부", "1MB를 넘습니다" in m and eq_count() == n0, m)
m = upload(admin, b"a" * (4 * 1024 * 1024), "huge.csv")
check("요청 자체가 너무 크면(3MB 초과) 413 대신 안내", "너무 큽니다" in m and 'name="file"' in admin.html, m)
check("xlsx·csv가 아니면 거부", "파일만 올릴 수 있습니다" in upload(admin, b"x", "a.txt"))
check("제목 행이 다르면 거부", "열이 없습니다" in upload(admin, "코드,종류\nA,B\n".encode(), "a.csv"))
check("UTF-8이 아닌 CSV 거부", "UTF-8" in upload(admin, as_file([row("BULK-K")]).decode("utf-8-sig").encode("cp949"), "a.csv"))
check("깨진 xlsx 거부", "엑셀 파일을 읽을 수 없습니다" in upload(admin, b"PK\x03\x04broken", "a.xlsx"))
check("빈 행만 있으면 거부", "등록할 장비 행이 없습니다" in upload(admin, "장비 코드,장비 종류 코드,초기 상태,이름,위치,설치일\n,,,,,\n".encode(), "a.csv"))
m = upload(admin, as_file([row("BULK-D", inst="2026-13-40"), row("BULK-L", loc="L" * 31)]), "a.csv")
check("설치일 형식·길이 오류", "설치일 형식이 올바르지 않습니다" in admin.html and "위치는 30자 이하" in admin.html)

# 미리보기 뒤 그 사이 같은 코드가 등록됨 (1) 등록 직전 다시 확인에서 걸림 → 아무것도 안 함 + 어느 행인지
upload(admin, as_file([row("BULK-11"), row("BULK-12"), row("BULK-13")]), "race.csv")
keep = rows_field(admin.html)
admin.post("/equipment/new", code="BULK-12", type="ETCH", name="먼저 등록", location="A", installed="2026-01-01")
n0 = eq_count()
m = admin.post("/equipment/import/commit", rows=keep)
check("등록 직전 다시 확인: 3행(BULK-12) 이미 있음 → 아무것도 등록 안 함 + 미리보기 다시",
      eq_count() == n0 and set(eq_codes("BULK-1")) == {"BULK-12"} and "3행(BULK-12): 이미 있는 장비 코드입니다" in admin.html
      and "ROLLBACK" in admin.html and "오류 <b>1</b>행" in admin.html, admin.html[-400:])

# (2) 다시 확인도 지난 뒤(아직 COMMIT 안 된 다른 등록과 경합) → 3행 INSERT에서 UNIQUE 위반 → 2행까지 넣은 것도 ROLLBACK
upload(admin, as_file([row("BULK-41"), row("BULK-42"), row("BULK-43")]), "race2.csv")
keep = rows_field(admin.html)
n0 = eq_count()
other = db.connect()
other.execute("INSERT INTO equipment (equipment_code, type_code, name, location, installed_at) VALUES ('BULK-42', 'ETCH', '경합', 'A', '2026-01-01')")
th = threading.Thread(target=lambda: admin.post("/equipment/import/commit", rows=keep))
th.start()
import time  # noqa: E402
time.sleep(1.5)                                    # 일괄 등록이 BULK-41을 넣고 BULK-42에서 기다리는 동안
other.commit()
other.close()
th.join()
check("중간 행 실패(DB UNIQUE): 전체 ROLLBACK(장비 수 = 경합 1대만 늘어남, 41·43 없음) + 3행(BULK-42) 안내",
      eq_count() == n0 + 1 and set(eq_codes("BULK-4")) == {"BULK-42"} and "3행(BULK-42)" in admin.html
      and "그 사이 다른 사람이" in admin.html and "ROLLBACK" in admin.html, admin.html[admin.html.find('role="alert"'):][:400])

# 업무 함수 직접: 3행을 넣은 직후 강제 오류 → 1~3행도 모두 취소
with db.connect() as _c:
    adm = dict(zip(("user_id", "login_id", "role"), _c.execute("SELECT user_id, login_id, role FROM app_user WHERE login_id = 'admin'").fetchone()))
n0 = eq_count()
c = db.connect()
try:
    services.import_equipment(c, adm, [row(f"BULK-2{i}", status="고장" if i == 1 else "") | {"row": i + 2} for i in range(5)], fail_at="row4")
    failed = False
except RuntimeError:
    failed = True
finally:
    c.close()
check("import_equipment fail_at=row4: 전체 ROLLBACK(장비·상태 이력 모두)", failed and eq_count() == n0 and not eq_codes("BULK-2"))
try:
    c = db.connect()
    services.import_equipment(c, {"user_id": 0, "login_id": "op_kim", "role": "OPERATOR"}, [row("BULK-31") | {"row": 2}])
    denied = False
except db.PermissionError:
    denied = True
finally:
    c.close()
check("import_equipment: OPERATOR 거부(업무 함수에서도)", denied and not eq_codes("BULK-3"))

# ---- 2차 개선: 역할별 첫 화면 · 장비 현황판 · 예약 시간표 · 수리 등록 미리보기
from datetime import date as _date  # noqa: E402
TODAY = datetime.now(services.KST).date()


def sql(q, args=()):
    with db.connect() as _c:
        return _c.execute(q, args).fetchall()


def section(h, sid):
    x = re.search(rf'<section id="{sid}">(.*?)</section>', h, re.S)
    return x.group(1) if x else ""


# 첫 화면 접근 권한·역할별 내용
check("첫 화면: 비로그인 → 로그인 화면", 'name="password"' in anon.get("/home"))
b_ = Browser()
b_.get("/login")
with b_.c.session_transaction() as ss:
    _tok = ss["csrf"]
r = b_.c.post("/login", data={"login_id": "op_kim", "password": PW, "csrf_token": _tok}, follow_redirects=True)
check("로그인 직후 첫 화면(/home)으로", r.request.path == "/home" and 'id="dash-mine"' in r.get_data(as_text=True), r.request.path)
h = kim.get("/home")
check("작업자 첫 화면: 내 예약·내 자격·[새 예약], 승인·수리 영역 없음", kim.status == 200 and 'id="dash-mine"' in h and 'id="dash-quals"' in h
      and 'href="/reservations/new">새 예약</a>' in h and "dash-pending" not in h and "dash-maint" not in h and "/approve" not in h)
uid = {k: v for k, v in sql("SELECT login_id, user_id FROM app_user")}
exp = {r_[0] for r_ in sql("""SELECT reservation_id FROM reservation WHERE user_id = %s
                               AND start_at >= %s::date AND start_at < %s::date + 2""", (uid["op_kim"], TODAY, TODAY))}
got = {int(x) for x in re.findall(r'<td data-label="번호" class="num">(\d+)</td>', section(h, "dash-mine"))}
check("작업자 첫 화면: 오늘·내일 내 예약 = DB", got == exp, (got, exp))
h = admin.get("/home")
npend = sql("SELECT count(*) FROM reservation WHERE status = 'PENDING'")[0][0]
pend_ids = [int(x) for x in re.findall(r'<td data-label="번호" class="num">(\d+)</td>', section(h, "dash-pending"))]
check("관리자 첫 화면: 승인 대기 N건 + 행마다 [승인] 바로·[반려] 확인 창", f"{npend}건" in section(h, "dash-pending")
      and pend_ids and all(f'action="/reservations/{i}/approve"' in h and f'data-action="/reservations/{i}/reject"' in h for i in pend_ids)
      and 'id="dash-running"' in h and 'id="dash-expiring"' in h and "dash-mine" not in h, (npend, pend_ids))
m = admin.post(f"/reservations/{pend_ids[0]}/approve", back="/home")
check("관리자 첫 화면에서 바로 승인 → 첫 화면으로 돌아옴", "승인했습니다" in m and 'id="dash-pending"' in admin.html
      and sql("SELECT status FROM reservation WHERE reservation_id = %s", (pend_ids[0],))[0][0] == "APPROVED", m)
h = eng.get("/home")
ndown = {r_[0] for r_ in sql("SELECT equipment_code FROM equipment WHERE status = 'DOWN'")}
check("엔지니어 첫 화면: 수리 목록·고장 장비 = DB·[수리 등록], 승인 없음", 'id="dash-maint"' in h and 'href="/maintenance/new">수리 등록</a>' in h
      and set(re.findall(r'<td data-label="장비" class="strong">([^<]+)</td>', section(h, "dash-down"))) == ndown and "/approve" not in h, ndown)

# 30일 안 만료 강조: op_kim에게 없는 종류의 자격을 20일 뒤 만료로 등록
held = {r_[0] for r_ in sql("SELECT type_code FROM operator_qualification WHERE user_id = %s", (uid["op_kim"],))}
newtype = sorted({r_[0] for r_ in sql("SELECT type_code FROM equipment_type")} - held)[0]
m = admin.post("/qualifications/new", login="op_kim", type=newtype, start=str(TODAY - timedelta(days=345)), end=str(TODAY + timedelta(days=20)))
h = kim.get("/home")
check("작업자 첫 화면: 30일 안 만료 자격 강조", "[OK]" in m and re.search(r'<tr class="soon">.*?곧 만료', section(h, "dash-quals"), re.S) is not None, m)
check("관리자 첫 화면: 곧 만료되는 자격에 표시", "op_kim" in section(admin.get("/home"), "dash-expiring"))

# 현황판: 상태가 DB와 일치, 종류 필터, 지금 사용자(이름은 관리자·본인에게만)
nowk = datetime.now(services.KST)
m = kim.post("/reservations/new", code="ETCH-03", start=(nowk + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M"),
             end=(nowk + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"), purpose="현황판 가동")
r6 = int(re.search(r"#(\d+)", m).group(1)) if "[OK]" in m else 0
admin.post(f"/reservations/{r6}/approve")
check("현황판 준비: op_kim ETCH-03 가동 시작", "[OK]" in kim.post(f"/operations/{r6}/start"), m)
cards = lambda h_: dict(re.findall(r'data-code="([^"]+)" data-status="([^"]+)"', h_))     # noqa: E731
h = admin.get("/board")
dbst = dict(sql("SELECT equipment_code, status FROM equipment"))
check("현황판: 모든 장비 카드 + 상태 = DB", cards(h) == dbst and dbst["ETCH-03"] == "RUNNING", (len(cards(h)), len(dbst)))
check("현황판: 상태 색 클래스 = 상태", all(f'class="eq-card st-{st}" href="/equipment/{c_}"' in h for c_, st in dbst.items()))
card = lambda h_, code_: re.search(rf'data-code="{code_}".*?</a>', h_, re.S).group(0)    # noqa: E731
kname, hname = dict(sql("SELECT login_id, name FROM app_user"))["op_kim"], dict(sql("SELECT login_id, name FROM app_user"))["op_han"]
check("현황판: 관리자는 지금 사용자 이름이 보임", f"사용 중: {kname}" in card(h, "ETCH-03"))
check("현황판: 본인은 '나', 다른 작업자에게는 이름 숨김", "사용 중: 나" in card(kim.get("/board"), "ETCH-03")
      and "다른 작업자" in card(han.get("/board"), "ETCH-03") and kname not in han.html)
nx = sql("""SELECT e.equipment_code, min(r.start_at) FROM equipment e JOIN reservation r ON r.equipment_id = e.equipment_id
            WHERE r.status IN ('PENDING','APPROVED') AND r.start_at > now() AND e.status = 'IDLE' GROUP BY 1 ORDER BY 1 LIMIT 1""")
check("현황판: 대기중 장비는 다음 예약 시각", nx and f"다음 예약 {services.fmt(nx[0][1])[5:]}" in card(h, nx[0][0]), nx)
h = admin.get("/board?type=CVD")
check("현황판 종류 필터", set(cards(h)) == {c_ for c_, t in sql("SELECT equipment_code, type_code FROM equipment") if t == "CVD"})
h = kim.get("/equipment/ETCH-03")
check("카드 → 장비 상세: 오늘 일정에 가동 중 예약", f"예약 #{r6}" in section(h, "today-schedule") and "상태 변경 이력" in h)

# 수리 등록 미리보기: 권한, 가동 중 예약은 막힘(blocked)
pv = lambda b, q: b.c.get("/maintenance/preview?" + q)    # noqa: E731
r = pv(anon, "code=ETCH-03&mode=now&hours=1")
check("수리 미리보기: 비로그인 401 · 작업자 403", r.status_code == 401 and pv(kim, "code=ETCH-03&mode=now&hours=1").status_code == 403)
j = pv(eng, "code=ETCH-03&mode=now&hours=1").get_json()
check("수리 미리보기: 가동 중 예약과 겹치면 '등록되지 않음'(blocked)", [x["id"] for x in j["blocked"]] == [r6] and j["cancel"] == [], j)
for bad in ("mode=now&hours=0", "mode=now&hours=nan", "mode=now&hours=inf", "mode=now&hours=x", "mode=plan&hours=2&start_date=2026-13-01&start_time=10:00"):
    check(f"수리 미리보기: 잘못된 값({bad}) → 400", pv(eng, "code=ETCH-03&" + bad).status_code == 400)
kim.post(f"/operations/{r6}/end", wafers="1", result="NORMAL")

# 예약 시간표: D(13일 뒤)에 ETCH-01 대기 10~12 · 승인 13~14
D = TODAY + timedelta(days=13)
m1 = kim.post("/reservations/new", code="ETCH-01", start=f"{D}T10:00", end=f"{D}T12:00", purpose="시간표 대기")
m2 = han.post("/reservations/new", code="ETCH-01", start=f"{D}T13:00", end=f"{D}T14:00", purpose="시간표 승인")
ra, rb = (int(re.search(r"#(\d+)", x).group(1)) for x in (m1, m2))
admin.post(f"/reservations/{rb}/approve")
h = kim.get(f"/timetable?date={D}")
rows = dict(re.findall(r'<tr class="[^"]*" data-code="([^"]+)">(.*?)</tr>', h, re.S))
etch = re.findall(r'<td class="slot ([^"]+)"', rows["ETCH-01"])
check("시간표: 장비 = 행, 08~22시 30분 칸 28개", len(rows) == len(dbst) and all(len(re.findall(r'<td class="slot', v)) == 28 for v in rows.values()))
check("시간표: 대기 연한 색(10:00~12:00) · 승인 진한 색(13:00~14:00)", etch[4:8] == ["s-pending"] * 4 and etch[10:12] == ["s-approved"] * 2 and etch[8] == "s-free", etch)
links = {c_: [qs(x) for x in re.findall(r'<a href="(/reservations/new\?[^"]+)"', v)] for c_, v in rows.items()}
e1 = {x["start"]: x["end"] for x in links["ETCH-01"]}
check("시간표 빈칸 링크: 장비·시작·종료(+2시간, 다음 일정 직전까지)", e1.get(f"{D}T09:00") == f"{D}T10:00" and e1.get(f"{D}T08:00") == f"{D}T10:00"
      and e1.get(f"{D}T12:00") == f"{D}T13:00" and e1.get(f"{D}T14:00") == f"{D}T16:00" and f"{D}T10:00" not in e1, e1)
busy = sql("""SELECT e.equipment_code, r.start_at, r.end_at FROM reservation r JOIN equipment e USING (equipment_id)
              WHERE r.status IN ('PENDING','APPROVED') AND r.start_at < %s::date + 2 AND r.end_at > %s::date
              UNION ALL SELECT e.equipment_code, coalesce(m.start_at, m.planned_start_at), m.planned_end_at FROM maintenance m JOIN equipment e USING (equipment_id)
              WHERE m.status IN ('SCHEDULED','IN_PROGRESS') AND coalesce(m.start_at, m.planned_start_at) < %s::date + 2""", (D, D, D))
def free(code_, a_, b_):
    return not any(c_ == code_ and s_.astimezone(services.KST).replace(tzinfo=None) < b_
                   and (e_ is None or e_.astimezone(services.KST).replace(tzinfo=None) > a_) for c_, s_, e_ in busy)
allok = all(x["code"] == c_ and free(c_, datetime.fromisoformat(x["start"]), datetime.fromisoformat(x["end"]))
            and x["start"][:10] == str(D) and x["start"][14:] in ("00", "30") for c_, ls in links.items() for x in ls)
check("시간표 빈칸 링크: 모든 링크의 장비·구간이 DB에서 비어 있음", allok and sum(map(len, links.values())) > 0)
valid = {t for (t,) in sql("""SELECT type_code FROM operator_qualification WHERE user_id = %s
                               AND CURRENT_DATE BETWEEN certified_at AND expires_at""", (uid["op_kim"],))}
etype = dict(sql("SELECT equipment_code, type_code FROM equipment"))
need = {c_ for c_ in rows if etype[c_] not in valid}
check("시간표: 자격 없는 장비 행은 회색 + '자격 필요' + 링크 없음", need and all("자격 필요" in rows[c_] and not links[c_] for c_ in need)
      and all("자격 필요" not in rows[c_] for c_ in rows if c_ not in need) and 'class="tt-off" data-code="' + sorted(need)[0] in h, need)
check("시간표: 고장 장비 행(WEB-01)은 신청 불가(링크 없음)", dbst.get("WEB-01") == "DOWN" and "고장 — 신청 불가" in rows.get("WEB-01", "") and not links.get("WEB-01"))
check("시간표 이전날·오늘·다음날", f'href="/timetable?date={D - timedelta(days=1)}"' in h and f'href="/timetable?date={D + timedelta(days=1)}"' in h
      and f'href="/timetable?date={TODAY}"' in h)
h2 = kim.get(f"/timetable?date={D}&type=ETCH")
check("시간표 장비 종류 필터(이전·다음날 링크도 유지)", set(re.findall(r'data-code="([^"]+)">', h2)) == {c_ for c_ in rows if etype[c_] == "ETCH"}
      and f'href="/timetable?date={D + timedelta(days=1)}&amp;type=ETCH"' in h2)
check("시간표: 지난 날짜는 링크 없음", "/reservations/new?" not in kim.get(f"/timetable?date={TODAY - timedelta(days=1)}"))
check("시간표 칸 설명: 작업자에게 다른 사람 이름 숨김, 관리자에게는 보임", hname not in h and "13:00~14:00 승인됨" in h
      and f"13:00~14:00 승인됨 · {hname}" in admin.get(f"/timetable?date={D}"))
h = kim.get(f"/reservations/new?code=ETCH-01&start={D}T09:00&end={D}T10:00")
check("빈칸 링크 → 신청 양식에 장비·날짜·시각이 채워짐", '<option value="ETCH-01"  selected>' in h.replace("\n", "").replace("            ", "")
      or re.search(r'<option value="ETCH-01"\s+selected>', h) is not None)
check("빈칸 링크 → 시작·종료 날짜·시각", f'name="start_date" value="{D}"' in h and f'name="end_date" value="{D}"' in h
      and "<option selected>09:00</option>" in h and "<option selected>10:00</option>" in h)
check("시간표는 보여 주기만: 겹치는 시간 신청은 여전히 거부", "이미 예약" in kim.post("/reservations/new", code="ETCH-01", start=f"{D}T11:00", end=f"{D}T13:00", purpose="겹침"))

# 수리 등록 미리보기 = 실제 자동 취소 (D 09:30부터 4시간 → 대기 10~12, 승인 13~14 두 건)
q = f"code=ETCH-01&mode=plan&start_date={D}&start_time=09:30&hours=4"
j = pv(eng, q).get_json()
expc = {r_[0] for r_ in sql("""SELECT r.reservation_id FROM reservation r JOIN equipment e USING (equipment_id)
                               WHERE e.equipment_code = 'ETCH-01' AND r.status IN ('PENDING','APPROVED')
                               AND tstzrange(r.start_at, r.end_at) && tstzrange(%s, %s)""", (datetime(D.year, D.month, D.day, 9, 30), datetime(D.year, D.month, D.day, 13, 30)))}
check("수리 미리보기: 자동 취소될 예약 = DB", {x["id"] for x in j["cancel"]} == expc == {ra, rb} and j["blocked"] == [], (j, expc))
check("수리 등록 화면: 미리보기 영역(JS 없으면 숨김)", 'id="maint-preview" role="status" aria-live="polite" hidden data-url="/maintenance/preview"' in eng.get("/maintenance/new"))
m = eng.post("/maintenance/new", mode="plan", code="ETCH-01", type="PM", hours="4", desc="미리보기 확인", start=f"{D}T09:30")
check("수리 미리보기 = 실제 자동 취소 결과", "[OK]" in m and f"{len(expc)}건 자동 취소" in m and all(f"#{i}" in m for i in expc), m)

# ---- 동시성: 같은 장비·같은 시간 예약 2건을 스레드 2개로 동시에 POST → 1건 성공, DB 1행
dc = (datetime.now(services.KST) + timedelta(days=40)).strftime("%Y-%m-%d")
cform = dict(code="ETCH-01", start=f"{dc}T03:00", end=f"{dc}T05:00", purpose="WEB-CONC", back="/reservations")
bs = [Browser("op_kim"), Browser("op_han")]
for b_ in bs:
    b_.get("/reservations")                      # 세션·CSRF 준비
msgs, gate = [None, None], threading.Barrier(2)
def fire(i):
    gate.wait()
    msgs[i] = bs[i].post("/reservations/new", **cform)
ths = [threading.Thread(target=fire, args=(i,)) for i in range(2)]
[t.start() for t in ths]; [t.join() for t in ths]
with db.connect() as _c:
    nrows = _c.execute("SELECT count(*) FROM reservation WHERE purpose = 'WEB-CONC'").fetchone()[0]
okc = sum("[OK]" in m for m in msgs); errc = sum("[ERROR]" in m for m in msgs)
check("웹 동시 신청 2건 → 성공 1·실패 1·DB 1행", okc == 1 and errc == 1 and nrows == 1, (msgs, nrows))

check("요청마다 연결 1개(동시 시험은 최대 2개), 모두 닫힘", opened[1] == 0 and opened[2] <= 2, opened)   # 동시성 시험에서만 2개
print(f"\n합계 {len(results)}건: 통과 {sum(results)}, 실패 {len(results) - sum(results)}")
if "--keep" not in sys.argv:                       # 시험이 COMMIT 한 데이터 정리: 시드 상태로 복원
    rc = subprocess.run([os.path.join(os.path.dirname(os.path.abspath(__file__)), "reset.sh")], capture_output=True, text=True)
    print("정리(reset.sh):", (rc.stdout or rc.stderr).strip())
sys.exit(0 if all(results) else 1)
