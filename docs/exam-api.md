# 知到（智慧树）作业 / 单元测验协议笔记

> 抓取自 2026-12 的 `onlineexamh5new` 前端：`minjs/base/2.js`（加解密与网关）、
> `minjs/*/e.min.js`（答题页逻辑）。只记录结构，不带账号数据。

## 网关

```
BASE = https://studentexam-api.zhihuishu.com
PATH = /student/gateway/t/v1
POST {BASE}{PATH}/...
Content-Type: application/x-www-form-urlencoded
body: secretStr=<AES 密文>
```

- 前端拦截器：所有 `gateway/t/v1` 请求，`data/params = { secretStr: yxyz(payload, key) }`。
- `key` 由 `labc(3)` 换取：把 `{<param>: <rsa 密文>}` POST 到密钥服务，返回 `rt.sl` 作为 AES 密钥。
  网关编号映射里 `3` 对应 `studentexam-api / taurusexam-api`，`5` 是 `newexam-api`，`13` 是 `onlineservice-api`。
- AES 模式与学习进度一致：**CBC/PKCS7**，`secretStr` 是 base64 密文。
- 响应：HTTP 200 + `{ currentTime, rt: {...}, status: "200" }`；`rt.msg` 为业务提示，
  `rt.score` / `rt.statu` 在提交时会返回，"请求成功" 不等于 "提交成功"，必须看 `rt`。

## 常用接口

| 用途 | 路径 | 关键参数 |
| --- | --- | --- |
| 我是谁 | `/student/getStudentHomework` | `recruitId`、`uuid`、`flag`、`courseId`、`pageSize`、`pageNum` |
| 打开试卷 | `/student/doHomework` | `recruitId`、`examId`、`stuExamId`、`isCreate=0` |
| 保存答案 | `/answer/saveStudentAnswer` | `stuExamAnswer`(JSON 字符串)、`recruitId` |
| 交卷 | `/answer/submitAnswer` | `stuExamId`、`recruitId`、`examId`、`useTime` |
| 重做 | `/student/applyRedo` | `recruitId`、`examId`、`stuExamId` |

- `flag=1` = 未提交/可作答，`flag=2` = 已提交（含分数）；其它 flag 目前返回空。
- 已提交卷调 `doHomework` 带 `isCreate=1` 会返回 `{"msg":"传入参数异常","status":"-1"}`：
  **新卷只能由页面「申请重做」对话框创建**（有剩余次数时会弹「你还有 N 次重做机会」）。
- `saveStudentAnswer` 可能被风控拦截：`{"currentStatus":-1,"msg":"滑块验证未通过，不能答题"}`，
  必须人工在页面过滑块后短时间内批量提交。

## 题目结构

`doHomework` 返回 `rt.stuExamQuestionList`（题干是 HTML 片段，字段名以 `s` 结尾）：

- `questionId`、`questionName`、`questionType`、`optionList[]`、`answerNum`
- `optionList[i]`：`id`、`content`、`isAnswer`
- 题干里的代码常被 HTML 转义（`&#39;`、`&quot;`），且末尾粘着中文问句 ——
  直接编译必失败，需要 `html.unescape` + 尾部散文裁剪（见 `cxrush/zhs/cexec.py`）。
- 页面明确提示：**「选择题选项顺序为随机排列，若要核对答案，请以选项内容为准」**，
  所以答案必须按「选项原文」匹配，不能按字母位置。

## 评分与重做

- 分数由平台给出，`10 题 / 100 分` 不等于「每题 10 分×对几题」，会出现 85 这类无法整除的分数。
- `backNum` 是剩余重做次数，`backStatus` 表示是否曾申请过重做。
- 同一份卷子反复提交会覆盖分数，所以「先小范围校准、再整卷提交」比盲目重做稳。
