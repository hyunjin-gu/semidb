"""웹 화면: python web.py → http://127.0.0.1:$WEB_PORT

- 업무 로직은 services.py(CLI와 공용)만 부른다. 여기에는 SQL이 없다.
- DB 연결은 요청마다 1개를 열고 요청이 끝나면 닫는다. 작업 스레드가 4개라 동시 연결도 최대 4개다.
- 변경은 모두 POST + CSRF 토큰. 오류는 errorhandler 한 곳에서 메시지로 바꾼다.
"""
import csv
import hmac
import io
import json
import logging
import math
import os
import re
import secrets
import sys
from datetime import datetime, timedelta
from functools import wraps
from urllib.parse import urlsplit

import psycopg
from flask import (Flask, Response, flash, g, jsonify, redirect, render_template, request, session, url_for)
from markupsafe import Markup, escape
from werkzeug.exceptions import HTTPException

import db
import services
import web_messages as wm

THREADS = 4
ROLLBACK = "변경 사항 없음(ROLLBACK)"
RES_STATUS = ["PENDING", "APPROVED", "REJECTED", "CANCELLED", "COMPLETED"]
MT_STATUS = ["SCHEDULED", "IN_PROGRESS", "DONE", "CANCELLED"]
MT_TYPES = ["PM", "REPAIR", "INSPECTION"]
ROLES = ["OPERATOR", "ENGINEER", "ADMIN"]
EQ_STATUS = ["IDLE", "RUNNING", "MAINTENANCE", "DOWN"]
PAGE_SIZES = (10, 20, 50)          # 목록 공통 '한 페이지 개수'. 기본은 db.PAGE_SIZE(20)
TIMES = [f"{h:02d}:{m:02d}" for h in range(24) for m in (0, 30)]     # 30분 단위 시각 선택

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or os.environ.get("FLASK_SECRET_KEY")   # db.py가 .env에서 읽어 둔다
if not app.secret_key or app.secret_key == "change_me":
    sys.exit("SECRET_KEY가 없거나 예시 값(change_me) 그대로입니다. .env.example을 참고해 .env에 새 값을 넣으세요.")
app.config.update(SESSION_COOKIE_NAME="eq_session", SESSION_COOKIE_HTTPONLY=True,
                  SESSION_COOKIE_SAMESITE="Lax", MAX_CONTENT_LENGTH=64 * 1024)

# (endpoint, 메뉴 이름, 허용 역할 — 빈 튜플은 모두)
MENU = [
    ("dashboard", "홈", ()),
    ("board", "현황판", ()),
    ("equipment", "장비", ()),
    ("reservations", "예약", ()),
    ("timetable", "시간표", ()),
    ("operations", "가동", ()),
    ("maintenance", "유지보수", ()),
    ("qualifications", "자격", ()),
    ("users", "사용자", ("ADMIN",)),
    ("stats", "통계", ("ADMIN",)),
]


# ------------------------------------------------------- 연결·세션·권한 ----
def conn():
    """이 요청의 DB 연결 (처음 쓸 때 1개만 연다)."""
    if "conn" not in g:
        g.conn = db.connect()
    return g.conn


@app.teardown_appcontext
def close_conn(_exc):
    c = g.pop("conn", None)
    if c is not None:
        c.close()


# 일괄 등록: 파일(최대 1MB, 업무 함수가 검사)과 미리보기 행 묶음을 받는 경로만 요청 크기 한도를 올린다
BIG_POST = {"equipment_import_preview": 3 * 1024 * 1024, "equipment_import_commit": 3 * 1024 * 1024,
            "equipment_import_errors": 3 * 1024 * 1024}


@app.before_request
def load_user_and_check_csrf():
    g.user = None
    if request.endpoint == "static":
        return None
    if request.endpoint in BIG_POST:
        request.max_content_length = BIG_POST[request.endpoint]
    if request.method == "POST":
        sent, want = request.form.get("csrf_token", ""), session.get("csrf", "")
        if not want or not hmac.compare_digest(sent.encode(), want.encode()):
            flash(f"화면이 만료되었습니다. 다시 시도하세요. {ROLLBACK}", "danger")
            return redirect(url_for("login"))
    if "user_id" in session:
        g.user = services.get_active_user(conn(), session["user_id"])   # 비활성화되면 바로 막는다
        if g.user is None:
            session.clear()
            flash("비활성화된 계정이라 로그아웃되었습니다", "danger")
    return None


def login_required(*roles):
    """로그인 + (roles가 있으면) 역할 검사. 업무 함수도 역할을 다시 검사한다."""
    def deco(f):
        @wraps(f)
        def inner(*a, **k):
            if g.user is None:
                return redirect(url_for("login"))
            services.require_role(g.user, *roles)
            return f(*a, **k)
        return inner
    return deco


@app.context_processor
def common():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    user = g.get("user")
    role = user["role"] if user else None

    def page_url(**kw):
        """지금 화면의 조회 조건을 유지한 채 일부만 바꾼 주소."""
        args = {**request.args.to_dict(), **(request.view_args or {}), **kw}
        return url_for(request.endpoint, **{k: v for k, v in args.items()
                                              if v not in (None, "") and k != "endpoint" and not k.startswith("_")})

    return {"user": user, "role": role, "csrf": session["csrf"], "page_url": page_url,
            "menu": [m for m in MENU if user and (not m[2] or role in m[2])],
            "STATUS": wm.STATUS, "ROLE": wm.ROLE, "MT_TYPE": wm.MT_TYPE, "label": wm.label, "josa": wm.josa,
            "PAGE_SIZES": PAGE_SIZES}


@app.template_global()
def asset(filename):
    """static 파일 주소 + ?v=수정시각 — 파일이 바뀌면 주소가 바뀌어 브라우저가 예전 CSS·JS를 쓰지 않는다."""
    try:
        v = int(os.path.getmtime(os.path.join(app.static_folder, filename)))
    except OSError:
        v = 0
    return url_for("static", filename=filename, v=v)


@app.template_filter("dt")
def dt_filter(ts):
    return services.fmt(ts) if ts else "-"


# ---------------------------------------------------------------- 오류 ----
app.jinja_env.filters["zip"] = zip


def _back():
    """변경 요청 뒤 돌아갈 곳. 폼의 back 값은 이 사이트 안 경로만 받는다."""
    b = request.form.get("back", "")
    u = urlsplit(b)
    ok = b.startswith("/") and not b.startswith("//") and "\\" not in b and not u.scheme and not u.netloc
    return b if ok and b.isprintable() else url_for("home")


# 등록 양식이 따로 있는 POST: 실패하면 입력값을 채운 양식 화면으로 돌아간다
FORM_PAGE = {"equipment_import_preview": "equipment_import", "equipment_create": "equipment_new", "reservation_create": "reservation_new",
             "maintenance_create": "maintenance_new", "qualification_create": "qualification_new",
             "operation_end": "operation_end_form"}


def _ctx():
    """오류 문장에 쓸 요청 값(장비 코드 등)"""
    return {"code": request.form.get("code") or (request.view_args or {}).get("code")}


def _fail(msg, status):
    if request.method == "POST":
        flash(f"[ERROR] {msg} {ROLLBACK}", "danger")
        # 다시 입력하지 않도록 폼 값을 한 번만 되돌려 준다 (쿠키 크기 때문에 긴 값은 버림)
        old = {k: v for k, v in request.form.items() if k not in ("csrf_token", "password", "back")}
        if sum(len(k) + len(v) for k, v in old.items()) < 600:
            session["old"] = {"_form": request.endpoint, **old}
        if request.endpoint in FORM_PAGE and status != 403:
            return redirect(url_for(FORM_PAGE[request.endpoint], **(request.view_args or {})))
        return redirect(_back())
    return render_template("error.html", message=msg), status


@app.errorhandler(db.AppError)
def app_error(e):
    return _fail(wm.friendly(e, _ctx()), 403 if isinstance(e, db.PermissionError) else 400)


@app.errorhandler(psycopg.Error)
def db_error(e):
    app.logger.error("DB 오류: %s", e)
    t = db.translate_error(e)
    if isinstance(t, db.AppError):
        t.__cause__ = e
        return _fail(wm.friendly(t, _ctx()), 400)
    if isinstance(e, psycopg.OperationalError):
        return _fail("데이터베이스에 연결할 수 없습니다. 잠시 후 다시 시도하세요.", 503)
    return _fail("입력 값을 처리할 수 없습니다.", 400)


@app.errorhandler(HTTPException)
def http_error(e):
    if e.code == 413:                     # 폼을 다시 읽으면 또 413이 나므로 바로 안내 화면으로
        flash(f"[ERROR] 올린 내용이 너무 큽니다. 파일은 1MB, {services.IMPORT_MAX_ROWS}행까지 올릴 수 있습니다. {ROLLBACK}", "danger")
        return redirect(url_for("equipment_import" if request.endpoint in BIG_POST else "home"))
    return _fail("없는 화면입니다." if e.code == 404 else f"{e.code} {e.name}", e.code)


@app.errorhandler(Exception)
def other_error(e):
    app.logger.exception("처리하지 못한 오류")
    return _fail("서버 오류가 발생했습니다.", 500)


@app.template_global()
def old_form(endpoint):
    """직전에 실패한 폼의 입력값(endpoint가 같을 때만, 한 번)."""
    old = session.get("old") or {}
    if old.get("_form") != endpoint:
        return {}
    return session.pop("old")


# ------------------------------------------------------------ 입력 해석 ----
def need(name, label):
    v = request.form.get(name, "").strip()
    if not v:
        raise db.ValidationError(f"{wm.josa(label, '이가')} 비어 있습니다. 입력하거나 고른 뒤 다시 눌러 주세요.")
    return v


def need_dt(name, label):
    """name(YYYY-MM-DD HH:MM 또는 ...THH:MM) 또는 name_date + name_time(양식의 날짜·시각 선택)"""
    v = request.form.get(name, "").strip()
    if not v:
        d, t = request.form.get(f"{name}_date", "").strip(), request.form.get(f"{name}_time", "").strip()
        if not (d and t):
            raise db.ValidationError(f"{wm.josa(label, '이가')} 비어 있습니다. 날짜와 시각을 골라 주세요.")
        v = f"{d} {t}"
    return db.parse_dt(v.replace("T", " ")[:16], label)


def need_num(name, label, kind=int):
    v = need(name, label)
    try:
        return kind(v)
    except ValueError:
        raise db.ValidationError(f"{label}에는 숫자만 넣어 주세요.")


def arg(name):
    return request.args.get(name, "").strip() or None


def arg_date(name, label):
    v = arg(name)
    return db.parse_date(v, label) if v else None


def arg_page():
    """쪽 번호: 0·음수·문자는 1쪽으로 (큰 쪽은 paginate가 마지막 쪽으로 맞춘다)"""
    return min(max(request.args.get("page", 1, type=int) or 1, 1), 1_000_000)


def arg_size():
    return choice(request.args.get("size", type=int), PAGE_SIZES, db.PAGE_SIZE)


def paginate(fetch):
    """fetch(page, size) → {"rows", "total"(없을 수 있음), "page"(있으면 실제로 읽은 쪽)}.
    범위를 넘은 쪽은 오류 대신 가장 가까운 유효 쪽(마지막 쪽)을 보여 준다."""
    page, size = arg_page(), arg_size()
    res = fetch(page, size)
    if res.get("total") is None or res.get("page", page) != page or (not res["rows"] and page > 1):
        total = res.get("total")
        if total is None:
            total = fetch(1, size).get("total") or 0
        page = min(page, max(-(-total // size), 1))
        res = fetch(page, size)
    total = res.get("total") or 0
    pages = max(-(-total // size), 1)
    return {"rows": res["rows"], "total": total, "page": page, "pages": pages, "size": size,
            "first": (page - 1) * size + 1 if total else 0, "last": min(page * size, total)}


def arg_sort(allowed, default, default_dir="asc"):
    """표 제목 정렬: sort=열, dir=asc|desc"""
    sort = choice(arg("sort"), allowed, default)
    return sort, choice(arg("dir"), ("asc", "desc"), default_dir if sort == default else "asc")


def choice(v, allowed, default=None):
    return v if v in allowed else default


def ok(msg, to=None, link=None):
    """성공 안내. link=(글자, 주소)면 메시지 끝에 바로가기를 붙인다."""
    session.pop("old", None)
    text = escape(f"[OK] {msg}")
    if link:
        text += Markup(' <a class="alert-link" href="{}">{}</a>').format(link[1], link[0])
    flash(Markup(text), "success")
    return redirect(to or _back())


def equipment_codes():
    return [r["equipment_code"] for r in services.search_equipment(conn(), size=500)["rows"]]


# ------------------------------------------------------------- 로그인 ----
@app.get("/")
def home():
    return redirect(url_for("dashboard" if g.user else "login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        try:
            user = services.authenticate(conn(), need("login_id", "아이디"), need("password", "비밀번호"))
        except db.AppError as e:
            flash(str(e), "danger")
            return render_template("login.html", login_id=request.form.get("login_id", "")), 401
        session.clear()
        session["user_id"] = user["user_id"]
        return redirect(url_for("home"))
    if g.user:
        return redirect(url_for("home"))
    return render_template("login.html", login_id="")


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ------------------------------------------------------- 역할별 첫 화면 ----
@app.get("/home")
@login_required()
def dashboard():
    c, u = conn(), g.user
    today = datetime.now(services.KST).date()
    d = {"today": today}
    if u["role"] == "ADMIN":
        d["pending"] = services.search_reservations_sorted(c, u, mine=False, status="PENDING", sort="start",
                                                           direction="asc", size=10)
        d["running"] = [b for b in services.get_equipment_board(c, u) if b["status"] == "RUNNING"]
        d["expiring"] = services.list_qualifications(c, u, None, 30)
    elif u["role"] == "ENGINEER":
        inprog = services.list_maintenance(c, None, "IN_PROGRESS", 1, 50)["rows"]
        sched = sorted(services.list_maintenance(c, None, "SCHEDULED", 1, 50)["rows"], key=lambda r: r["planned_start_at"])
        d["maint"] = inprog + sched[:10]
        d["down"] = [b for b in services.get_equipment_board(c, u) if b["status"] == "DOWN"]
    else:
        d["mine"] = services.search_reservations_sorted(c, u, mine=True, date_from=today, date_to=today + timedelta(days=1),
                                                        sort="start", direction="asc", size=50)["rows"]
        d["quals"] = services.list_qualifications(c, u)
    return render_template("dashboard.html", **d)


# ------------------------------------------------------------ 장비 현황판 ----
@app.get("/board")
@login_required()
def board():
    c = conn()
    types = services.list_equipment_types(c)
    tcode = choice(arg("type"), [t["type_code"] for t in types])
    return render_template("board.html", rows=services.get_equipment_board(c, g.user, tcode), types=types, tcode=tcode)


# ------------------------------------------------------------ 예약 시간표 ----
TT_OPEN, TT_SLOTS, TT_STEP = 8, 28, timedelta(minutes=30)         # 08:00부터 30분 칸 28개 = 22:00
TT_RANK = {"s-maint": 3, "s-approved": 2, "s-pending": 1}


def _tt_class(it):
    return "s-maint" if it["kind"] == "maintenance" else "s-approved" if it["status"] == "APPROVED" else "s-pending"


def _tt_tip(it):
    a = services.fmt(it["start"])
    when = f"{a[11:]}~완료될 때까지" if it["end"] is None else wm.span(a, services.fmt(it["end"]))
    return f"{when} {it['label']}" + (" (내 예약)" if it["mine"] else f" · {it['who']}" if it["who"] else "")


def _timetable_rows(tt, day):
    """장비마다 30분 칸 28개: 일정이 있으면 색·설명, 비어 있고 신청할 수 있으면 신청 양식 주소(시작 = 그 칸, 종료 = +2시간 또는 다음 일정 직전)."""
    now = datetime.now(services.KST).replace(tzinfo=None)
    base = datetime(day.year, day.month, day.day, TT_OPEN)
    rows = []
    for t in tt:
        e = t["equipment"]
        reason = ("자격 필요" if not t["qualified"] else
                  f"{wm.label(e['status'])} — 신청 불가" if e["status"] in ("DOWN", "MAINTENANCE") else None)
        cells = []
        for i in range(TT_SLOTS):
            a = base + TT_STEP * i
            b = a + TT_STEP
            on = [it for it in t["items"] if it["start"] < b and (it["end"] is None or it["end"] > a)]
            if on:
                cells.append({"t": a, "cls": _tt_class(max(on, key=lambda x: TT_RANK[_tt_class(x)])),
                              "title": " / ".join(_tt_tip(x) for x in on)})
                continue
            link = None
            if reason is None and a >= now:
                end = a + timedelta(hours=2)
                for it in t["items"]:
                    if a < it["start"] < end:
                        end = it["start"]
                link = url_for("reservation_new", code=e["equipment_code"], start=f"{a:%Y-%m-%dT%H:%M}", end=f"{end:%Y-%m-%dT%H:%M}")
            title = (f"{a:%H:%M}~{b:%H:%M} 비어 있음 — 누르면 신청" if link else
                     f"{a:%H:%M} 지난 시간" if a < now and reason is None else f"{a:%H:%M} {reason}" if reason else f"{a:%H:%M}")
            cells.append({"t": a, "cls": "s-free" if link else "s-off", "title": title, "link": link})
        rows.append({"e": e, "reason": reason, "cells": cells})
    return rows


@app.get("/timetable")
@login_required()
def timetable():
    c = conn()
    today = datetime.now(services.KST).date()
    day = arg_date("date", "날짜") or today
    types = services.list_equipment_types(c)
    tcode = choice(arg("type"), [t["type_code"] for t in types])
    rows = _timetable_rows(services.get_timetable(c, g.user, day, tcode), day)
    return render_template("timetable.html", rows=rows, day=day, today=today, types=types, tcode=tcode,
                           hours=range(TT_OPEN, TT_OPEN + TT_SLOTS // 2), prev=day - timedelta(days=1), next=day + timedelta(days=1))


# --------------------------------------------------------------- 장비 ----
@app.get("/equipment")
@login_required()
def equipment():
    c = conn()
    sort, direction = arg_sort(("code", "type", "name", "location", "status"), "code")
    types = services.list_equipment_types(c)
    flt = (choice(arg("type"), [t["type_code"] for t in types]), choice(arg("status"), EQ_STATUS), arg("keyword"))
    res = paginate(lambda p, n: services.search_equipment_sorted(c, *flt, sort, direction, p, n))
    return render_template("equipment.html", res=res, types=types, statuses=EQ_STATUS, sort=sort, dir=direction)


@app.get("/equipment/new")
@login_required("ADMIN")
def equipment_new():
    return render_template("equipment_new.html", types=services.list_equipment_types(conn()))


@app.get("/equipment/<code>")
@login_required()
def equipment_detail(code):
    c, today = conn(), datetime.now(services.KST).date()
    e = services.get_equipment(c, code)
    lo, hi = f"{today}T00:00", f"{today + timedelta(days=1)}T00:00"          # 오늘과 겹치는 일정만
    today_items = [x for x in services.get_day_schedule(c, g.user, code, today)
                   if x["start"] < hi and (x["end"] is None or x["end"] > lo)]
    return render_template("equipment_detail.html", e=e, today=today, today_items=today_items,
                           upcoming=services.list_upcoming_reservations(c, code),
                           maint=services.get_maintenance_history(c, code),
                           history=services.get_status_history(c, code, today - timedelta(days=90), today))


@app.post("/equipment/new")
@login_required("ADMIN")
def equipment_create():
    code = need("code", "장비 코드")
    services.register_equipment(conn(), g.user, code, need("type", "종류"), need("name", "이름"),
                                need("location", "위치"), db.parse_date(need("installed", "설치일"), "설치일"))
    return ok(f"장비 {wm.josa(code, '을를')} 등록했습니다. 지금부터 예약을 받을 수 있습니다.",
              url_for("equipment_detail", code=code), ("장비 목록 보기", url_for("equipment")))


# ------------------------------------------------------ 장비 일괄 등록 ----
@app.get("/equipment/import")
@login_required("ADMIN")
def equipment_import():
    return render_template("equipment_import.html", xlsx=services.openpyxl is not None,
                           max_rows=services.IMPORT_MAX_ROWS, types=services.list_equipment_types(conn()))


def _download(data, mimetype, name):
    return Response(data, mimetype=mimetype, headers={"Content-Disposition": f"attachment; filename={name}"})


@app.get("/equipment/import/template.<any(xlsx, csv):ext>")
@login_required("ADMIN")
def equipment_import_template(ext):
    types = [t["type_code"] for t in services.list_equipment_types(conn())]
    data, mime = services.equipment_import_file(ext, types=types)
    return _download(data, mime, f"equipment_template.{'xlsx' if mime.endswith('sheet') else 'csv'}")


def _posted_rows():
    """미리보기 화면이 돌려보낸 행 묶음(JSON). 서버가 다시 확인하므로 형식만 본다."""
    try:
        rows = json.loads(request.form.get("rows", ""))
        if not isinstance(rows, list) or not rows or len(rows) > services.IMPORT_MAX_ROWS:
            raise ValueError
        return [{k: str(r.get(k, ""))[:300] for k, _ in services.IMPORT_COLUMNS} | {"row": int(r.get("row", 0))}
                for r in rows]
    except (ValueError, TypeError, AttributeError):
        raise db.ValidationError("미리보기 내용을 읽을 수 없습니다. 파일을 다시 올려 주세요.")


def _render_preview(checked, error=None):
    ok_rows = sum(1 for r in checked if not r["errors"])
    keep = [{k: r[k] for k, _ in services.IMPORT_COLUMNS} | {"row": r["row"]} for r in checked]
    return render_template("equipment_import_preview.html", rows=checked, ok_rows=ok_rows, bad_rows=len(checked) - ok_rows,
                           rows_json=json.dumps(keep, ensure_ascii=False), error=error), (409 if error else 200)


@app.post("/equipment/import/preview")
@login_required("ADMIN")
def equipment_import_preview():
    f = request.files.get("file")
    if f is None or not f.filename:
        raise db.ValidationError("파일을 고르지 않았습니다. [파일 선택]으로 엑셀이나 CSV 파일을 골라 주세요.")
    data = f.stream.read(services.IMPORT_MAX_BYTES + 1)
    rows = services.parse_equipment_file(f.filename, data)
    return _render_preview(services.preview_equipment_import(conn(), g.user, rows))


@app.post("/equipment/import/commit")
@login_required("ADMIN")
def equipment_import_commit():
    rows = _posted_rows()
    try:
        done = services.import_equipment(conn(), g.user, rows)
    except db.AppError as e:              # 전부 ROLLBACK됨: 지금 상태로 다시 확인한 미리보기와 이유를 보여 준다
        return _render_preview(services.preview_equipment_import(conn(), g.user, rows),
                               f"[ERROR] {wm.friendly(e)} {ROLLBACK}")
    return render_template("equipment_import_done.html", done=done)


@app.post("/equipment/import/errors.<any(xlsx, csv):ext>")
@login_required("ADMIN")
def equipment_import_errors(ext):
    bad = [r for r in services.preview_equipment_import(conn(), g.user, _posted_rows()) if r["errors"]]
    data, mime = services.equipment_import_file(ext, bad, with_errors=True)
    return _download(data, mime, f"equipment_errors.{'xlsx' if mime.endswith('sheet') else 'csv'}")


@app.post("/equipment/<code>/edit")
@login_required("ADMIN")
def equipment_edit(code):
    services.update_equipment(conn(), g.user, code, need("name", "이름"), need("location", "위치"))
    return ok(f"{code} 정보를 저장했습니다.")


@app.post("/equipment/<code>/status")
@login_required("ENGINEER", "ADMIN")
def equipment_status(code):
    new = need("status", "상태")
    old = services.change_equipment_status(conn(), g.user, code, new, need("reason", "사유"))
    return ok(f"{code} 상태 변경: {wm.label(old)} → {wm.label(new)}")


# --------------------------------------------------------------- 예약 ----
LEGACY_RES_SORT = {"start_desc": ("start", "desc"), "start_asc": ("start", "asc")}


@app.get("/reservations")
@login_required()
def reservations():
    c, admin = conn(), g.user["role"] == "ADMIN"
    scope = choice(arg("scope"), ("mine", "all", "pending"), "all" if admin else "mine")
    status = "PENDING" if scope == "pending" else choice(arg("status"), RES_STATUS)
    if arg("sort") in LEGACY_RES_SORT:                   # 예전 주소(sort=start_asc) 호환
        sort, direction = LEGACY_RES_SORT[arg("sort")]
    else:                                                 # 승인 대기는 먼저 시작하는 것부터
        sort, direction = arg_sort(("id", "equipment", "start", "status"), "start",
                                   "asc" if scope == "pending" else "desc")
    flt = dict(code=arg("code"), mine=scope == "mine", status=status,
               date_from=arg_date("from", "시작일"), date_to=arg_date("to", "종료일"), sort=sort, direction=direction)
    res = paginate(lambda p, n: services.search_reservations_sorted(c, g.user, page=p, size=n, **flt))
    pending = (services.search_reservations_sorted(c, g.user, mine=False, status="PENDING", size=1)["total"] or 0
               if admin else 0)
    return render_template("reservations.html", res=res, scope=scope, sort=sort, dir=direction,
                           pending=pending, statuses=RES_STATUS, codes=equipment_codes())


def _arg_dt(name):
    """주소의 YYYY-MM-DDTHH:MM 값 (형식이 틀리면 무시)"""
    v = arg(name) or ""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", v):
        return None
    try:
        return datetime.strptime(v, "%Y-%m-%dT%H:%M")
    except ValueError:
        return None


def _next_hour():
    """기본 시작 = 다음 정각"""
    now = datetime.now(services.KST).replace(tzinfo=None)
    return now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)


def _split_dt(o, name, default):
    """양식의 날짜·시각 칸 값: 직전 입력값(name_date/name_time 또는 name) → 없으면 default"""
    if o.get(f"{name}_date"):
        return o[f"{name}_date"], o.get(f"{name}_time", "")
    if o.get(name):
        v = o[name].replace("T", " ")
        return v[:10], v[11:16]
    return default.strftime("%Y-%m-%d"), default.strftime("%H:%M")


@app.get("/reservations/new")
@login_required()
def reservation_new():
    o = old_form("reservation_create")
    start = _arg_dt("start") or _next_hour()                    # 시간표 빈칸에서 오면 ?start=…&end=…
    end = _arg_dt("end")
    end = end if end and end > start else start + timedelta(hours=2)
    s_date, s_time = _split_dt(o, "start", start)
    e_date, e_time = _split_dt(o, "end", end)
    return render_template("reservation_new.html", o=o, eqs=services.list_reservable_equipment(conn(), g.user),
                           code=o.get("code") or arg("code"), times=TIMES, today=datetime.now(services.KST).date(),
                           s_date=s_date, s_time=s_time, e_date=e_date, e_time=e_time)


@app.get("/reservations/schedule")
def reservation_schedule():
    """신청 화면 일정 막대용 읽기 전용 JSON: ?code=장비&date=YYYY-MM-DD → 그날(~다음 날) 예약·수리 구간.
    로그인 필수(미로그인 401). 다른 사람 이름은 ADMIN에게만. 안내용일 뿐, 신청 판단은 업무 함수·DB 제약이 한다."""
    if g.user is None:
        return jsonify(error="로그인이 필요합니다. 다시 로그인해 주세요."), 401
    try:
        code = arg("code")
        if not code:
            raise db.ValidationError("장비가 비어 있습니다. 장비를 골라 주세요.")
        day = db.parse_date(arg("date"), "날짜")
        items = services.get_day_schedule(conn(), g.user, code, day)
    except db.AppError as e:
        return jsonify(error=wm.friendly(e, {"code": arg("code")})), 400
    return jsonify(code=code, date=str(day), open="08:00", close="22:00", slot=30, items=items)


@app.post("/reservations/new")
@login_required()
def reservation_create():
    code = need("code", "장비")
    start, end = need_dt("start", "시작 시각"), need_dt("end", "종료 시각")
    rid, status = services.create_reservation(conn(), g.user, code, start, end, need("purpose", "목적"))
    when = wm.span(services.fmt(start), services.fmt(end))
    after = "관리자 승인을 기다리는 중입니다." if status == "PENDING" else f"현재 상태: {wm.label(status)}."
    return ok(f"예약 {wm.josa("#" + str(rid), "을를")} 신청했습니다({code}, {when}). {after}",
              url_for("reservations", scope="mine"), ("내 예약 보기", url_for("reservations", scope="mine")))


@app.post("/reservations/<int:rid>/approve")
@login_required("ADMIN")
def reservation_approve(rid):
    services.approve_reservation(conn(), g.user, rid)
    return ok(f"예약 {wm.josa("#" + str(rid), "을를")} 승인했습니다. 신청자가 예약 시간에 가동할 수 있습니다.")


@app.post("/reservations/<int:rid>/reject")
@login_required("ADMIN")
def reservation_reject(rid):
    services.reject_reservation(conn(), g.user, rid, need("reason", "반려 사유"))
    return ok(f"예약 {wm.josa("#" + str(rid), "을를")} 반려했습니다. 신청자의 예약 목록에 사유가 표시됩니다.")


@app.post("/reservations/<int:rid>/cancel")
@login_required()
def reservation_cancel(rid):
    services.cancel_reservation(conn(), g.user, rid, need("reason", "취소 사유"))
    return ok(f"예약 {wm.josa("#" + str(rid), "을를")} 취소했습니다. 그 시간은 다른 사람이 예약할 수 있습니다.")


# --------------------------------------------------------------- 가동 ----
@app.get("/operations")
@login_required()
def operations():
    c = conn()
    scope = choice(arg("scope"), ("mine", "all"), "all")
    flt = (arg("code"), g.user["login_id"] if scope == "mine" else arg("login"))
    total = services.count_usage_history(c, *flt)
    res = paginate(lambda p, n: {"rows": services.get_usage_history(c, *flt, n, (p - 1) * n), "total": total})
    return render_template("operations.html", ready=services.list_operable_reservations(c, g.user), res=res,
                           scope=scope, codes=equipment_codes())


@app.get("/operations/<int:rid>/end")
@login_required()
def operation_end_form(rid):
    r = next((x for x in services.list_operable_reservations(conn(), g.user)
              if x["reservation_id"] == rid and x["started_at"]), None)
    if r is None:                       # 이미 종료했거나 남의 예약: 안내 후 가동 화면으로
        if not session.get("_flashes"):
            flash(f"[ERROR] {wm.friendly(db.StateError(f'예약 #{rid}에 진행 중인 가동 기록이 없습니다'))}", "danger")
        return redirect(url_for("operations"))
    return render_template("operation_end.html", r=r, o=old_form("operation_end"))


@app.post("/operations/<int:rid>/start")
@login_required()
def operation_start(rid):
    op_id, started = services.start_operation(conn(), g.user, rid)
    return ok(f"예약 #{rid} 가동을 시작했습니다({services.fmt(started)}, 가동 #{op_id}). 장비는 가동중입니다. "
              "작업이 끝나면 [가동 종료]를 눌러 웨이퍼 수를 기록하세요.")


@app.post("/operations/<int:rid>/end")
@login_required()
def operation_end(rid):
    wafers, result = need_num("wafers", "웨이퍼 수"), need("result", "결과")
    op_id, started, ended = services.end_operation(conn(), g.user, rid, wafers, result,
                                                   request.form.get("note", "").strip() or None)
    hours = (ended - started).total_seconds() / 3600
    return ok(f"예약 #{rid} 가동을 종료했습니다({hours:.2f}시간, 웨이퍼 {wafers}, {wm.label(result)}). 장비는 대기중으로 돌아갔습니다.",
              url_for("operations"), ("가동 이력 보기", url_for("operations", scope="mine")))


# ----------------------------------------------------------- 유지보수 ----
def _maint_ok(msg, m, to=None):
    if m["cancelled"]:
        msg += f" 겹친 예약 {len(m['cancelled'])}건 자동 취소: " + ", ".join(f"#{i}" for i in m["cancelled"]) \
               + " (신청자 목록에 취소로 표시됩니다)"
    return ok(msg, to)


@app.get("/maintenance")
@login_required()
def maintenance():
    c = conn()
    flt = (arg("code"), choice(arg("status"), MT_STATUS))
    res = paginate(lambda p, n: services.list_maintenance(c, *flt, p, n))
    return render_template("maintenance.html", res=res, statuses=MT_STATUS, codes=equipment_codes())


@app.get("/maintenance/new")
@login_required("ENGINEER")
def maintenance_new():
    o = old_form("maintenance_create")
    s_date, s_time = _split_dt(o, "start", _next_hour())
    return render_template("maintenance_new.html", o=o, kinds=MT_TYPES, codes=equipment_codes(), times=TIMES,
                           code=o.get("code") or arg("code"), s_date=s_date, s_time=s_time,
                           today=datetime.now(services.KST).date())


@app.get("/maintenance/preview")
def maintenance_preview():
    """수리 등록 화면용 읽기 전용 JSON: ?code=&mode=plan|now&start_date=&start_time=&hours=
    → 이 시간에 자동 취소될 예약(cancel)과 등록을 막는 가동 중 예약(blocked). ENGINEER·ADMIN만."""
    if g.user is None:
        return jsonify(error="로그인이 필요합니다. 다시 로그인해 주세요."), 401
    try:
        services.require_role(g.user, "ENGINEER", "ADMIN")
        code = arg("code")
        if not code:
            raise db.ValidationError("장비가 비어 있습니다. 장비를 골라 주세요.")
        try:
            hours = float(arg("hours") or "")
        except ValueError:
            raise db.ValidationError("예상 시간에는 숫자만 넣어 주세요.")
        if not (math.isfinite(hours) and 0 < hours <= 24 * 365):
            raise db.ValidationError("예상 시간은 0보다 크고 8760 이하여야 합니다")
        start = None if arg("mode") == "now" else db.parse_dt(f"{arg('start_date')} {arg('start_time')}", "예정 시작")
        p = services.preview_maintenance_cancel(conn(), g.user, code, start, hours)
    except db.PermissionError as e:
        return jsonify(error=wm.friendly(e)), 403
    except db.AppError as e:
        return jsonify(error=wm.friendly(e, {"code": arg("code")})), 400
    return jsonify(p)


@app.post("/maintenance/new")
@login_required("ENGINEER")
def maintenance_create():
    """mode=now 즉시 시작, mode=plan 예정 등록"""
    code, kind = need("code", "장비"), need("type", "유형")
    hours, desc = need_num("hours", "예상 시간", float), need("desc", "내용")
    if not 0 < hours <= 24 * 365:
        raise db.ValidationError("예상 시간은 0보다 크고 8760 이하여야 합니다")
    if request.form.get("mode") == "plan":
        m = services.schedule_maintenance(conn(), g.user, code, kind, need_dt("start", "예정 시작"), hours, desc)
        return _maint_ok(f"유지보수 #{m['id']} 예정을 등록했습니다({code}, "
                         f"{wm.span(services.fmt(m['start']), services.fmt(m['planned_end']))}).", m, url_for("maintenance"))
    m = services.start_maintenance(conn(), g.user, code, kind, hours, desc)
    return _maint_ok(f"유지보수 {wm.josa("#" + str(m['id']), "을를")} 시작했습니다. {code} {wm.label(m['old_status'])} → 수리중.", m,
                     url_for("maintenance"))


@app.post("/maintenance/<int:mid>/begin")
@login_required("ENGINEER")
def maintenance_begin(mid):
    m = services.begin_maintenance(conn(), g.user, mid)
    return _maint_ok(f"예정 유지보수 {wm.josa("#" + str(mid), "을를")} 시작했습니다. 장비 {wm.label(m['old_status'])} → 수리중.", m)


@app.post("/maintenance/<int:mid>/cancel")
@login_required("ENGINEER")
def maintenance_cancel(mid):
    services.cancel_scheduled_maintenance(conn(), g.user, mid)
    return ok(f"예정 유지보수 {wm.josa("#" + str(mid), "을를")} 취소했습니다. 이때 자동 취소된 예약은 되살리지 않으니 필요하면 다시 신청하도록 알려 주세요.")


@app.post("/maintenance/<int:mid>/done")
@login_required("ENGINEER")
def maintenance_done(mid):
    services.complete_maintenance(conn(), g.user, mid)
    return ok(f"유지보수 {wm.josa("#" + str(mid), "을를")} 완료했습니다. 장비는 대기중으로 돌아가 예약을 받을 수 있습니다.")


# --------------------------------------------------------------- 자격 ----
@app.get("/qualifications")
@login_required()
def qualifications():
    c = conn()
    days = request.args.get("expiring", type=int)
    if days is not None:
        days = min(max(days, 0), 36500)
    rows = services.list_qualifications(c, g.user, arg("login"), days)
    res = paginate(lambda p, n: {"rows": rows[(p - 1) * n:p * n], "total": len(rows)})    # 목록은 한 번에 읽고 나눈다
    return render_template("qualifications.html", res=res, expiring=days)


@app.get("/qualifications/new")
@login_required("ADMIN")
def qualification_new():
    return render_template("qualification_new.html", o=old_form("qualification_create"),
                           types=services.list_equipment_types(conn()), login=arg("login"))


@app.post("/qualifications/new")
@login_required("ADMIN")
def qualification_create():
    login_id = need("login", "아이디")
    _, tcode, a, b = services.grant_qualification(
        conn(), g.user, login_id, need("type", "장비 종류"),
        db.parse_date(need("start", "취득일"), "취득일"), db.parse_date(need("end", "만료일"), "만료일"))
    return ok(f"{login_id}의 {tcode} 자격을 등록했습니다({a} ~ {b}). 이 기간에는 {tcode} 장비를 예약·가동할 수 있습니다.",
              url_for("qualifications", login=login_id))


# ------------------------------------------------------------- 사용자 ----
@app.get("/users")
@login_required("ADMIN")
def users():
    flt = (arg("keyword"), choice(arg("role"), ROLES))
    res = paginate(lambda p, n: services.list_users(conn(), g.user, *flt, p, n))
    return render_template("users.html", res=res, roles=ROLES)


@app.post("/users/<login_id>/deactivate")
@login_required("ADMIN")
def user_deactivate(login_id):
    services.deactivate_user(conn(), g.user, login_id)
    return ok(f"{login_id} 계정을 비활성화했습니다. 이 사용자는 더 이상 로그인할 수 없습니다.")


# --------------------------------------------------------------- 통계 ----
def _stats_input():
    """기간(기본 최근 90일)과 장비 종류. 종류는 코드로 받아 이름으로 바꾼다."""
    today = datetime.now(services.KST).date()
    to = arg_date("to", "종료일") or today
    lo = arg_date("from", "시작일") or to - timedelta(days=89)
    types = services.list_equipment_types(conn())
    names = {t["type_code"]: t["type_name"] for t in types}
    tcode = choice(arg("type"), names)
    return lo, to, types, tcode, names.get(tcode)


@app.get("/stats")
@login_required("ADMIN")
def stats():
    lo, to, types, tcode, tname = _stats_input()
    usage = services.get_usage_statistics(conn(), g.user, lo, to, tname)
    monthly = services.get_monthly_type_statistics(conn(), g.user, lo, to, tname)
    months = sorted({r["month"] for r in monthly})
    hours = {(r["month"], r["type_name"]): float(r["run_hours"] or 0) for r in monthly}
    series = [{"label": t["type_name"], "slot": i, "data": [hours.get((m, t["type_name"]), 0) for m in months]}
              for i, t in enumerate(types) if any(r["type_name"] == t["type_name"] for r in monthly)]
    chart = {"codes": [r["equipment_code"] for r in usage], "util": [float(r["utilization_pct"]) for r in usage],
             "months": months, "series": series}
    return render_template("stats.html", lo=lo, to=to, types=types, tcode=tcode,
                           usage=usage, monthly=monthly, chart=chart)


@app.get("/stats/<any(usage, monthly):kind>.csv")
@login_required("ADMIN")
def stats_csv(kind):
    lo, to, _types, _tcode, tname = _stats_input()
    if kind == "usage":
        rows = services.get_usage_statistics(conn(), g.user, lo, to, tname)
        head = ["장비", "종류", "가동 횟수", "웨이퍼", "가동(h)", "유지보수(h)", "가동률(%)"]
    else:
        rows = services.get_monthly_type_statistics(conn(), g.user, lo, to, tname)
        head = ["월", "종류", "가동 횟수", "웨이퍼", "가동(h)", "중단 횟수"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(head)
    w.writerows(r.values() for r in rows)
    return Response("\ufeff" + buf.getvalue(), mimetype="text/csv",      # BOM: 엑셀 한글
                    headers={"Content-Disposition": f"attachment; filename={kind}_{lo}_{to}.csv"})


if __name__ == "__main__":
    from waitress import serve
    logging.getLogger("waitress.queue").setLevel(logging.ERROR)   # 요청이 잠깐 밀릴 때의 경고는 숨긴다
    port = int(os.environ.get("WEB_PORT", "15817"))
    print(f"http://127.0.0.1:{port} (Ctrl-C로 종료)", flush=True)
    serve(app, host="127.0.0.1", port=port, threads=THREADS)
