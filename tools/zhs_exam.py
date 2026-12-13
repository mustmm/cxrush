"""知到单元测验批量答题（开发/自用脚本）。

依赖浏览器里已登录的知到页面：脚本通过 ego-browser 在页面上下文执行
``window.__zsapi(path, body)``，由页面里的 ``labc``/``yxyz`` 完成签名加密。

用法：
    python tools/zhs_exam.py list
    python tools/zhs_exam.py run --all
    python tools/zhs_exam.py run --name 第四章
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cxrush.config import load_env  # noqa: E402
from cxrush.store import Store  # noqa: E402

load_env()  # 把 .env 里的 CXRUSH_LLM_KEY 读进环境变量
from cxrush.zhs.exam import BRIDGE_JS, answer_item, as_answer, parse_paper  # noqa: E402
from cxrush.zhs.solver import ZhsSolver  # noqa: E402

MJS = os.getenv("EGO_BROWSER_MJS") or (
    r"C:\Users\Mutsumi\.dsh\profiles\desktop\node_modules"
    r"\dsh-ego-browser\runtime\ego-linux\bin\ego-browser.mjs"
)


def _node(js: str, timeout: int = 180) -> str:
    proc = subprocess.run(["node", MJS], input=js.encode("utf-8"),
                          capture_output=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace")[-400:])
    out = proc.stdout.decode("utf-8", "replace")
    marker = "@@DSH_RESULT@@"
    idx = out.rfind(marker)
    return out[idx + len(marker):].strip() if idx >= 0 else out.strip()


def _eval(expr: str) -> object:
    js = ("await page.evaluate(" + json.dumps(BRIDGE_JS) + ");\n"
          "const r = await page.evaluate(" + json.dumps(expr) + ");\n"
          "console.log('@@DSH_RESULT@@' + JSON.stringify(r));")
    raw = _node(js)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"raw": raw[:400]}


def api(path: str, body: dict) -> dict:
    return _eval(f"window.__zsapi({json.dumps(path)}, {json.dumps(body, ensure_ascii=False)})")  # type: ignore[return-value]


def whoami() -> dict:
    js = r"""
(function(){
  var ck = document.cookie.match(/CASLOGC=([^;]+)/);
  var uuid = ck ? JSON.parse(decodeURIComponent(ck[1])).uuid : '';
  var rid = sessionStorage.getItem('recruitId') || '';
  var sid = 0;
  try {
    var app = document.querySelector('#app');
    if (app && app.__vue__ && app.__vue__.$store) sid = app.__vue__.$store.state.schoolId || 0;
  } catch (e) {}
  return {uuid: uuid, recruitId: rid, schoolId: sid, url: location.href.slice(0, 80)};
})()
"""
    return _eval(js)  # type: ignore[return-value]


def list_homeworks(info: dict, flag: int = 1) -> list[dict]:
    """flag=1 未提交；flag=2 已提交（含可重做/已批阅）。"""
    rec = api("/exam/getSingleRecruit", {"recruitId": int(info["recruitId"]),
                                        "dateFormate": str(__import__("time").time_ns() // 10**6)})
    course_id = (rec.get("rt") or {}).get("courseId")
    data = api("/student/getStudentHomework", {
        "recruitId": info["recruitId"], "courseId": course_id, "uuid": info["uuid"],
        "flag": flag, "pageSize": 100, "pageNum": 0,
    })
    rows = ((data.get("rt") or {}).get("studentHomeworkList") or [])
    for r in rows:
        r["_courseId"] = course_id
    return rows


def open_paper(info: dict, row: dict):
    body = {
        "recruitId": info["recruitId"], "examId": row["examId"],
        "studentExamId": row["id"], "schoolId": info["schoolId"],
        "courseId": row.get("_courseId") or row.get("courseId"),
        "dateFormate": str(__import__("time").time_ns() // 10**6),
    }
    data = api("/student/doHomework", body)
    if data.get("status") != "200":
        raise RuntimeError(f"开卷失败: {data.get('msg')}")
    paper = parse_paper(data, recruit_id=body["recruitId"],
                        course_id=str(body["courseId"]), school_id=int(body["schoolId"]),
                        student_exam_id=str(row["id"]))
    return paper


def submit(paper, answers: dict[int, str]) -> dict:
    items, missing = [], []
    for q in paper.questions:
        raw = answers.get(q.index, "")
        val = as_answer(q, raw) if q.options else raw
        if not val:
            missing.append(q.index + 1)
        items.append(answer_item(paper, q, val))
    if missing:
        # 空答案会被服务端判 -1，卷面提交成功但只有 0 分，宁可中止
        raise RuntimeError(f"第 {missing} 题没解析出选项，已中止提交（不会交白卷）")
    saved = []
    for item in items:
        r = api("/answer/saveStudentAnswer",
                {"stuExamAnswer": json.dumps([item], ensure_ascii=False),
                 "recruitId": paper.recruit_id})
        saved.append(r.get("status"))
    if any(str(x) != "200" for x in saved):
        raise RuntimeError(f"答题记录保存失败: {saved}")
    res = api("/answer/submit", {
        "recruitId": paper.recruit_id, "examId": paper.exam_id,
        "stuExamId": paper.student_exam_id, "achieveCount": len(paper.questions),
    })
    return {"saved": saved, "submit": res}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["list", "run"])
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--name", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--redo", action="store_true",
                    help="从「已提交」列表里挑（重做已交的卷子）")
    args = ap.parse_args()

    info = whoami()
    if not info.get("recruitId"):
        print("✗ 浏览器里没有知到会话：请先打开 https://onlineexamh5new.zhihuishu.com/stuExamWeb.html 对应课程")
        return 2
    rows = list_homeworks(info, flag=2 if args.redo else 1)
    if args.redo and not rows:
        rows = list_homeworks(info, flag=2)
    if args.action == "list":
        print(f"课程 {rows[0]['courseName'] if rows else '?'} 共 {len(rows)} 份")
        for r in rows:
            flag = "已交" if r.get("score") not in (None, "") else "待做"
            print(f"  [{flag}] {r['examName']:<14} {r['problemNum']}题/{r['totalScore']}分 "
                  f"state={r.get('state')} backStatus={r.get('backStatus')} "
                  f"截止 {r['endDate']} score={r['score']}")
        return 0

    todo = rows if args.all else [r for r in rows if args.name and args.name in r["examName"]]
    if not todo:
        print("没有匹配的测验")
        return 1

    store = Store()
    solver = ZhsSolver(store=store)
    log_path = ROOT / ".state" / "zhs_exam_log.json"
    log = json.loads(log_path.read_text("utf-8")) if log_path.exists() else []
    for r in todo:
        if not args.redo and r.get("score") not in (None, ""):
            print(f"跳过（已交）：{r['examName']} {r['score']}分")
            continue
        print(f"\n== {r['examName']}（{r['problemNum']} 题 / {r['totalScore']} 分）"
              + ("  [重做]" if args.redo else ""))
        paper = open_paper(info, r)
        print(f"   开卷成功，{len(paper.questions)} 题")
        solved = solver.solve(paper.questions)
        print(f"   {solved.summary()}")
        for q in paper.questions:
            ans = solved.answers.get(q.index, "")
            print(f"   {q.index + 1}. [{q.type_name}] {q.stem[:34]} → {ans}")
        if args.dry_run:
            print("   （dry-run，不提交）")
            continue
        out = submit(paper, solved.answers)
        rt = out["submit"].get("rt") or {}
        print(f"   提交: {out['submit'].get('msg')} score={rt.get('score')} statu={rt.get('statu')}")
        log.append({"exam": r["examName"], "examId": r["examId"], "score": rt.get("score"),
                    "saved": out["saved"]})
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(json.dumps(log, ensure_ascii=False, indent=1), "utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
