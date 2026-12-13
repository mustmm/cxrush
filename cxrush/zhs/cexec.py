"""把题干里的 C 代码真跑一遍，用它来定「程序运行结果」类选择题。

大模型做这类题（`printf` 输出、指针/数组偏移）经常算错，而题目本身给的就是
可编译代码——直接 `gcc` 跑出来比任何投票都准。本机有 MinGW 时走这条快路，
没有就返回 None，调用方继续用模型答案。
"""

from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import tempfile

_GCC_CANDIDATES = (
    r"D:\MinGW64\bin\gcc.exe",
    r"C:\MinGW\bin\gcc.exe",
    r"C:\mingw64\bin\gcc.exe",
    "gcc",
)

CODE_START = re.compile(r"#\s*include\s*<")
# 题干里也常出现「没有 #include 的片段」：int x=1,y=1;x!=y?x++:x--;printf("%d",x);
SNIPPET_START = re.compile(
    r"(?:^|[\s。：:(（,])((?:int|float|double|char|long|short|unsigned|void|struct|switch|for|while)"
    r"\s+[\s\S]+)$")
MAIN_RE = re.compile(r"\b(int|void)\s+main\s*\(|\bmain\s*\(")
FUNC_RE = re.compile(r"^\s*(?:[A-Za-z_]\w*[\s*]+)+[A-Za-z_]\w*\s*\([^;]*\)\s*\{", re.M)


def find_gcc() -> str | None:
    for cand in _GCC_CANDIDATES:
        if os.path.sep in cand:
            if os.path.exists(cand):
                return cand
        else:
            found = shutil.which(cand)
            if found:
                return found
    return None


def _trim_tail(code: str) -> str:
    """保留代码、丢掉尾部的中文问句。

    不能按 `}` 截断：`char s[80]={'\\0'};` 里的花括号是初始化器，按最后一对 `}` 截
    会把后面的 `strcpy/printf` 整段砍掉（跑出来是空输出）。这里改成从末尾逐行丢
    弃「像中文散文」的行：含 4 个以上汉字、且不含 `;`、`(`、`)`、`printf` 之类的代码特征。
    """
    lines = [ln for ln in code.strip().split("\n")]
    while lines:
        last = lines[-1].strip()
        if not last:
            lines.pop()
            continue
        han = len(re.findall(r"[\u4e00-\u9fff]", last))
        looks_like_prose = han >= 4 and not re.search(r"[;{}()=]", last)
        if looks_like_prose or re.match(r"^[（(]\s*[）)]\s*$", last):
            lines.pop()
            continue
        break
    out = "\n".join(lines).strip()
    # 同一行里代码后面紧跟中文问句：只在问句明显不是代码的一部分时切
    out = re.sub(r"（\s*）\s*$", "", out).strip()
    m = re.search(r"[。；]\s*(?:下列|以下|则|程序|输出|结果|该|问)", out)
    if m:
        out = out[: m.start()].strip()
    return out


def extract_code(stem: str) -> str | None:
    """从题干里抠出 C 源码；题干常把代码接在问句后面。"""
    # 平台返回的题干是 HTML 片段：`&#39;`、`&quot;`、`&lt;` 直接编译会全错
    text = html.unescape((stem or "").replace("\u00a0", " "))
    m = CODE_START.search(text)
    if m:
        code = _trim_tail(text[m.start():])
        return code if "{" in code or ";" in code else None
    m = SNIPPET_START.search(text)
    if m:
        code = _trim_tail(m.group(1))
        if ("{" in code or ";" in code) and len(code) > 8:
            return code
    return None


def _fix_directives(src: str) -> str:
    """`#include <stdio.h>float fn(...)` 挤成一行会让预处理器吃掉后面整段 → 断行。"""
    src = re.sub(r"#\s*include\s*<[^>]*>", lambda m: m.group(0) + "\n", src)
    src = re.sub(r"#\s*define\s+(\w+)[ \t]+(\(\s*[-+]?\d+\s*\)|[-+]?\d+(?:\.\d+)?|\"[^\"]*\"|\w+)",
                 lambda m: f"#define {m.group(1)} {m.group(2)}\n", src)
    return re.sub(r"\n{2,}", "\n", src).strip()


HEADERS = "#include <stdio.h>\n#include <string.h>\n#include <math.h>\n"


def program_variants(code: str) -> list[str]:
    """给出候选源码：原样补头文件；再把语句包进 main() 兜底。"""
    body = _fix_directives(code)
    has_main = bool(MAIN_RE.search(body))
    has_func = bool(FUNC_RE.search(body))
    out: list[str] = []

    if CODE_START.search(body):
        src = body
    else:
        src = HEADERS + body
    if not has_main and not has_func:
        src = src + "\nint main(){ return 0; }\n"
    out.append(src)

    if not has_main:
        stmts = re.sub(r"^\s*#\s*(include|define)[^\n]*\n", "", body, flags=re.M)
        if has_func:
            wrapped = HEADERS + stmts + "\nint main(){ return 0; }\n"
        else:
            wrapped = HEADERS + "int main(){\n" + stmts + "\nreturn 0;\n}\n"
        out.append(wrapped)
    return [s for s in dict.fromkeys(out) if s.strip()]


def build_program(code: str) -> str:
    return program_variants(code)[0]


def _workdir() -> str:
    """gcc 要往 TEMP 写临时文件；沙箱下系统 Temp 可能不可写，所以自己指定。"""
    base = os.path.join(os.getenv("CXRUSH_HOME") or tempfile.gettempdir(), "ctmp")
    os.makedirs(base, exist_ok=True)
    return tempfile.mkdtemp(prefix="q", dir=base)


def run_c(stem: str, *, timeout: float = 15.0, gcc: str | None = None) -> str | None:
    """编译并运行题干里的代码，返回 stdout（失败返回 None）。"""
    gcc = gcc or find_gcc()
    if not gcc:
        return None
    code = extract_code(stem)
    if not code:
        return None
    for src in program_variants(code):
        out = _run_src(src, gcc, timeout)
        if out is not None:
            return out
    return None


def _run_src(src: str, gcc: str, timeout: float) -> str | None:
    workdir = _workdir()
    cpath = os.path.join(workdir, "q.c")
    epath = os.path.join(workdir, "q.exe")
    env = dict(os.environ)
    env.update({"TEMP": workdir, "TMP": workdir, "TMPDIR": workdir})
    try:
        with open(cpath, "w", encoding="utf-8") as fh:
            fh.write(src)
        build = subprocess.run([gcc, "-w", "-o", epath, cpath], capture_output=True,
                               text=True, timeout=timeout, env=env)
        if build.returncode != 0 or not os.path.exists(epath):
            return None
        proc = subprocess.run([epath], capture_output=True, text=True, timeout=timeout,
                              input="", encoding="utf-8", errors="replace", env=env, cwd=workdir)
        return (proc.stdout or "") + (proc.stderr or "")
    except Exception:
        return None
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def normalize_output(text: str) -> str:
    return re.sub(r"\s+", "", text or "").replace("，", ",")


def match_option(output: str, options: list[str]) -> str | None:
    """把运行输出对到选项文本；返回选中的选项原文。

    先要精确相等（`Orange` 不能因为 `Apple Orange Melon` 更"长"就被抢走），
    之后再退化为包含关系，且优先选**最短**的候选，避免长选项吃掉短输出。
    """
    out = normalize_output(output)
    if not out:
        return None
    norm = [(opt, normalize_output(opt)) for opt in options]
    for opt, cand in norm:
        if cand and cand == out:
            return opt
    hits = [(len(cand), opt) for opt, cand in norm
            if cand and (cand in out or out in cand)]
    if hits:
        return min(hits)[1]
    return None
