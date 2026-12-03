"""作答页解析 / 交卷载荷 / 分数回读的回归测试。

SAMPLE 按 2026-12 学习通真实作答页（mooc-ans/work/doHomeWorkNew）的 DOM 精简而来：
题目块是 ``.singleQuesId[data=<num>]``，题型看 ``.TiMu[data=<qtype>]``，
选项是 ``span.num_option[data]`` + ``a`` 文本，判断题的 data 是 true/false。
"""
from cxrush.api.quiz import build_payload, parse_quiz, parse_score, submit_ok
from cxrush.models import QuestionType

SAMPLE = """
<html><head><title>做作业</title></head><body>
<form id="form1" method="post" action="addStudentWorkNewWeb?_classId=200000001&courseid=100000001&token=abc">
  <input type="hidden" name="courseId" value="100000001">
  <input type="hidden" name="classId" value="200000001">
  <input type="hidden" name="workId" value="54896872">
  <input type="hidden" name="workAnswerId" value="55626993">
  <input type="hidden" name="workRelationId" value="54896872">
  <input type="hidden" name="fullScore" value="100.0">
  <input type="hidden" name="enc_work" value="encwork">
  <input type="hidden" name="answer405528129" value="">
  <input type="hidden" name="answertype405528129" value="0">
  <input type="hidden" name="answerwqbid" value="">
  <div class="singleQuesId" data="405528129">
    <div class="TiMu newTiMu" data="0">
      <div class="Zy_TItle"><span class="newZy_TItle">【单选题】</span>下列哪项不属于"龙飞凤舞"章节研究的形式?</div>
      <ul class="Zy_ulTop">
        <li onclick="addChoice(this);" qid="405528129" qtype="0">
          <label><span class="num_option choice405528129" name="answer405528129" data="A">A</span><a>远古图腾</a></label>
        </li>
        <li onclick="addChoice(this);" qid="405528129" qtype="0">
          <label><span class="num_option choice405528129" name="answer405528129" data="B">B</span><a>青铜铭文</a></label>
        </li>
      </ul>
    </div>
  </div>
  <div class="singleQuesId" data="405528134">
    <div class="TiMu newTiMu" data="3">
      <div class="Zy_TItle"><span class="newZy_TItle">【判断题】</span>山顶洞人的装饰品标志着上层建筑的开始。</div>
      <ul class="Zy_ulTop">
        <li><label><span class="num_option choice405528134" data="true">对</span><a>对</a></label></li>
        <li><label><span class="num_option choice405528134" data="false">错</span><a>错</a></label></li>
      </ul>
    </div>
  </div>
</form>
</body></html>
"""

RESULT = """
<html><body>
<div class="DividerBox"><div class="dividerCon">
  <span class="ans_number">第1次作答<i></i></span>
  <span class="achievement">本次成绩<i>100</i>分</span>
</div></div>
<div class="fr newAnswerScore"><span class="scoreNum">10.0</span>分</div>
</body></html>
"""


def test_parse_questions_and_fields():
    quiz = parse_quiz(SAMPLE, page_url="https://mooc1.chaoxing.com/mooc-ans/work/doHomeWorkNew?workId=54896872")
    assert len(quiz.questions) == 2
    assert quiz.form_fields["workId"] == "54896872"
    assert quiz.answer_id == "55626993"
    assert quiz.relation_id == "54896872"
    assert quiz.total_score == 100.0
    assert quiz.action.startswith("addStudentWorkNewWeb")


def test_types_options_and_answer_fields():
    quiz = parse_quiz(SAMPLE)
    single, judge = quiz.questions
    assert single.type == QuestionType.SINGLE
    assert [o.label for o in single.options] == ["A", "B"]
    assert [o.text for o in single.options] == ["远古图腾", "青铜铭文"]
    assert single.answer_field == "answer405528129"
    assert single.raw_id == "405528129"
    assert judge.type == QuestionType.JUDGE
    assert [o.label for o in judge.options] == ["true", "false"]


def test_stem_strips_type_label():
    quiz = parse_quiz(SAMPLE)
    stem = quiz.questions[0].stem
    assert stem.startswith("下列哪项")
    assert "单选题" not in stem


def test_build_payload_sets_answers_and_wqbid():
    quiz = parse_quiz(SAMPLE)
    payload = build_payload(quiz, {0: "B", 1: "true"})
    assert payload["answer405528129"] == "B"
    assert payload["answer405528134"] == "true"
    # 页面 JS 的 toadd() 会拼「题号,」列表，缺了服务端就回「无效的参数：code-1！」
    assert payload["answerwqbid"] == "405528129,405528134,"
    assert payload["pyFlag"] == ""
    assert payload["courseId"] == "100000001"


def test_parse_score_uses_total_not_per_question():
    assert parse_score(RESULT) == 100.0
    assert parse_score("<html><body>没有分数</body></html>") is None


def test_submit_ok():
    assert submit_ok({"status": True})
    assert submit_ok({"msg": "success!"})
    assert not submit_ok({"status": False, "msg": "无效的参数：code-1！"})
