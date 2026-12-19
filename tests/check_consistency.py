"""문서·SQL·코드 일관성 점검 (읽기 전용). 사용: .venv/bin/python tests/check_consistency.py"""
import ast, re, sys, pathlib
import openpyxl
R = pathlib.Path(__file__).resolve().parent.parent
bad = []
def chk(ok, msg):
    print(("OK   " if ok else "FAIL ") + msg)
    if not ok: bad.append(msg)

sql = (R/"sql/queries.sql").read_text(encoding="utf-8")
blocks = dict((m.group(1), m.group(2).strip()) for m in re.finditer(r"-- @(QRY-\d+)[^\n]*\n(.*?)(?=\n-- @QRY-|\Z)", sql, re.S))
ids = sorted(blocks)
chk(ids == [f"QRY-{i:02d}" for i in range(1, 56)], f"queries.sql QRY-01~55 ({len(ids)}개)")

wb = openpyxl.load_workbook(R/"docs/SemiDB_spec.xlsx")
norm = lambda t: re.sub(r"\s+", " ", re.sub(r"--[^\n]*", "", t)).strip().rstrip(";").strip()
qs = {}
for r in wb["Query"].iter_rows(values_only=True):
    if r[0] and str(r[0]).startswith("QRY-"): qs[r[0]] = r
chk(sorted(qs) == ids, "xlsx Query 시트 QRY 번호 = queries.sql")
hdr = [c.value for c in wb["Query"][1]] if False else None
# SQL 열 찾기: queries.sql 본문과 같은 셀이 있는지
diff = []
for q in ids:
    if not any(isinstance(c, str) and norm(c) == norm(blocks[q]) for c in qs.get(q, ())):
        diff.append(q)
chk(not diff, f"xlsx SQL 원문 = queries.sql ({'불일치 ' + ','.join(diff) if diff else f'{len(ids)}건 일치'})")

# 코드: 함수별 사용 QRY (헬퍼 포함)
# CLI 모듈은 services.py 함수를 부르므로, 호출을 따라가며 QRY를 모은다
files = ["services","auth","equipment","qualification","reservation","operation","maintenance","report"]
funcs = {}
for f in files:
    src = (R/"src"/f"{f}.py").read_text(encoding="utf-8")
    for n in ast.parse(src).body:
        if isinstance(n, ast.FunctionDef):
            calls = set()
            for c in ast.walk(n):
                if isinstance(c, ast.Call) and isinstance(c.func, ast.Name): calls.add((f, c.func.id))
                if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and getattr(c.func.value, "id", "") == "services":
                    calls.add(("services", c.func.attr))
            funcs[(f, n.name)] = (set(re.findall(r"QRY-\d+", ast.get_source_segment(src, n))), calls)
def closure(key, seen):
    if key not in funcs or key in seen: return set()
    seen.add(key)
    return funcs[key][0].union(*(closure(c, seen) for c in funcs[key][1]))
code = {k: closure(k, set()) for k in funcs}
allcode = set().union(*code.values())
chk(allcode >= (set(ids) - {"QRY-29"}) , f"코드에서 쓰이지 않는 QRY: {sorted(set(ids)-allcode)}")
chk("QRY-29" in (R/"src"/"db.py").read_text(encoding="utf-8"), "QRY-29는 db.run_transaction이 실행")

# 함수 시트 / CLAUDE.md 표와 비교
md = (R/"CLAUDE.md").read_text(encoding="utf-8")
claude = {}
for m in re.finditer(r"^\| (\w+)\.py \| (.+?) \| ([\d,/ ]+) \|$", md, re.M):
    claude[(m.group(1), m.group(2))] = m.group(3)
xl = {}
fh = None
for r in wb["Function"].iter_rows(values_only=True):
    if r[0] and str(r[0]).startswith("FUNC-"):
        xl[r[0]] = r
chk(sorted(xl) == [f"FUNC-{i:02d}" for i in range(1, len(xl) + 1)], f"xlsx Function 시트 FUNC-01~{len(xl):02d} ({len(xl)}개, 번호 연속)")
txt = lambda r: " | ".join(str(c) for c in r if c)
wr = {"create_reservation","review_reservation","cancel_reservation","start_operation","end_operation","start_maintenance","schedule_maintenance","begin_maintenance","cancel_scheduled_maintenance","complete_maintenance","register_equipment","change_equipment_status","grant_qualification"}
svc_src = (R/"src"/"services.py").read_text(encoding="utf-8")
svc_tx = {n.name for n in ast.parse(svc_src).body if isinstance(n, ast.FunctionDef) and "run_transaction" in ast.get_source_segment(svc_src, n)}
def svc_q(name, seen=None):                # services 함수: 코드의 QRY + 트랜잭션이면 QRY-29 (호출한 함수 포함)
    seen = seen if seen is not None else set()
    if ("services", name) not in funcs or name in seen: return set()
    seen.add(name)
    q = set(funcs[("services", name)][0]) | ({"QRY-29"} if name in svc_tx else set())
    for f2, n2 in funcs[("services", name)][1]:
        if f2 == "services": q |= svc_q(n2, seen)
    return q
for t in xl.values():                      # 웹·공통 함수(소스 파일 src/services.py) 행
    if "services.py" in str(t[7]):
        xq = set(re.findall(r"QRY-\d+", str(t[5])))
        chk(xq == svc_q(t[1]), f"services.{t[1]}: 코드 {sorted(svc_q(t[1]))} / xlsx {sorted(xq)}")
svc_public = {n.name for n in ast.parse(svc_src).body if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")}
chk(svc_public <= {t[1] for t in xl.values()}, f"services.py 공개 함수가 모두 Function 시트에 있음 {sorted(svc_public - {t[1] for t in xl.values()})}")
for (f, name), u in sorted(code.items()):
    if f == "services": continue          # 위에서 따로 비교 (CLI 모듈 행은 아래)
    if name.startswith("_") or name in ("main", "work", "require_role"): continue
    row = [t for t in xl.values() if re.search(rf"\b{name}\b", txt(t))]
    if not row: 
        if name in wr or f != "db": chk(False, f"xlsx Function 시트에 {f}.{name} 없음")
        continue
    xq = set(re.findall(r"QRY-\d+", txt(row[0])))
    exp = u | ({"QRY-29"} if name in wr else set())
    chk(xq == exp, f"{f}.{name}: 코드 {sorted(exp)} / xlsx {sorted(xq)}")
# CLAUDE.md 표: 숫자 집합 비교
for (f, fn), nums in claude.items():
    names = re.findall(r"[a-z_]+", fn.split("(")[0])
    codeset = set()
    for n in names:
        if (f, n) in code: codeset |= code[(f, n)]
    cn = {f"QRY-{int(x):02d}" for x in re.findall(r"\d+", nums)}
    if names and all((f, n) in code for n in names):
        ex = codeset | ({"QRY-29"} if any(n in wr for n in names) else set())
        chk(cn == ex, f"CLAUDE.md {f}.py {fn}: 표 {sorted(cn)} / 코드 {sorted(ex)}")

# CLI: app.py COMMANDS vs CLAUDE.md vs md
app = (R/"src"/"app.py").read_text(encoding="utf-8")
cb = app[app.index("COMMANDS"):app.index("FAIL_STEPS")]
cmds = set(re.findall(r'\("(\w+)",\s*"([\w-]+)"\)', cb))
scen = (R/"docs/SemiDB_user-scenario.md").read_text(encoding="utf-8")
alltxt = md + scen + " ".join(c for ws in wb for r in ws.iter_rows(values_only=True) for c in r if isinstance(c, str))
miss = [f"{a} {b}" for a, b in sorted(cmds) if not re.search(rf"\b{a} {b}\b", md)]
chk(not miss, f"app.py 명령 {len(cmds)}개가 CLAUDE.md CLI에 모두 있음 {miss}")
miss = [f"{a} {b}" for a, b in sorted(cmds) if not re.search(rf"\b{a} {b}\b", scen + alltxt)]
chk(not miss, f"app.py 명령이 문서(md/xlsx)에 모두 있음 {miss}")

# BR
for name, t in (("CLAUDE.md", md), ("md", scen), ("xlsx", alltxt)):
    miss = [f"BR-{i}" for i in range(1, 11) if f"BR-{i}" not in t.replace("BR-10", "BR-X10") or (i == 1 and "BR-1 " not in t and "BR-1|" not in t and "BR-1\n" not in t and "BR-1:" not in t and "BR-1," not in t and "BR-1)" not in t and "BR-1 " not in t)]
    chk("BR-10" in t and all(re.search(rf"BR-{i}(?!\d)", t) for i in range(1, 11)), f"{name}: BR-1~10 모두 있음")

# TEST 번호
tx = [r[0] for r in wb["Test"].iter_rows(values_only=True) if r[0] and str(r[0]).startswith("TEST-")]
chk(tx == [f"TEST-{i:02d}" for i in range(1, len(tx) + 1)], f"xlsx Test 시트 TEST-01~{len(tx):02d} (번호 연속)")
mdt = sorted(set(re.findall(r"\| (TEST-\d\d) \|", scen)))
chk(mdt == tx, f"md 4.7 결과표 TEST 번호 = xlsx ({len(mdt)}개)")
res = {r[0]: r[6] for r in wb["Test"].iter_rows(values_only=True) if r[0] and str(r[0]).startswith("TEST-")}
chk(all(v == "통과" for v in res.values()), f"xlsx 결과 열: {sorted(set(res.values()))}")
for pat in ["DATABASE_URL", "fab_equipment", "approved_by", ":5432"]:
    chk(pat not in re.sub(r"`approved_by`\s*→\s*`reviewed_by`", "", alltxt), f"낡은 표현 없음: {pat}")
print("\n불일치", len(bad), "건"); sys.exit(1 if bad else 0)
