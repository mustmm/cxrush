"""cexec（题干代码真跑）与选项匹配的单元测试。"""

from cxrush.zhs.cexec import build_program, extract_code, match_option, normalize_output, program_variants


def test_extract_code_unescapes_html_entities():
    stem = (
        "以下程序的运行结果是（ ）。\n"
        "char s[80]={&#39;\\0&#39;};\n"
        "strcpy(s,&#39;abc&#39;);\n"
        "printf(&#34;%s&#34;, s);\n"
    )
    code = extract_code(stem)
    assert code is not None
    assert "&" not in code  # HTML 实体已还原
    assert "\\0" in code
    # 末行的 printf 不能被裁掉，否则跑出来是空输出
    assert "printf" in code


def test_extract_code_returns_none_without_code():
    assert extract_code("下列变量名合法的是（ ）。") is None


def test_program_variants_covers_raw_and_main_wrapper():
    raw = 'printf("%d", 1 + 2);'
    variants = program_variants(raw)
    assert len(variants) == 2
    assert "int main" in variants[1]
    assert variants[0].count("printf") == 1


def test_build_program_injects_missing_headers():
    built = build_program("int main(){ printf(\"x\"); return 0; }")
    assert "#include <stdio.h>" in built


def test_normalize_output_strips_whitespace_noise():
    assert normalize_output("  0\n1 \t 2  ") == "012"


def test_match_option_prefers_exact_match():
    options = ["Apple Orange Melon", "Orange", "Melon"]
    assert match_option("Orange", options) == "Orange"


def test_match_option_returns_none_when_absent():
    assert match_option("Banana", ["Apple", "Melon"]) is None
