# 同类项目对比与借鉴

动手前扫了一遍生态，结论是：**没有哪个项目同时做到「协议直连 + 可校准签名 + 题库/LLM 三级答题」**，
所以 cxrush 的组合是新的，但每一块都能找到被验证过的实现参照。

| 项目 | 流派 | 核心机制 | 我们借了什么 |
|---|---|---|---|
| [dongfang281127/xuexitong_addon](https://github.com/dongfang281127/xuexitong_addon) | 浏览器扩展（content script） | 进入章节页后读 DOM 判断任务点状态，点「一键完成」 | 任务点"是否完成"以服务端 `isPassed` / 页面状态为准，不自己记账 |
| [wjrmnc/chaoxing-auto-study](https://github.com/wjrmnc/chaoxing-auto-study) | Python 脚本 + 浏览器 | 视频播放计时 + AI 答题；提交走 `btnBlueSubmit()` → `/work/validate` → `form1submit()`，`version()` 里 `getEnc()` 出加密参数；点击超时 4s 后 `force=True` 降级重试 | 两段式提交：先校验再交卷；失败要有降级路径而不是直接放弃 |
| [tooplick/nekro_chaoxing_study](https://github.com/tooplick/nekro_chaoxing_study) | 纯协议 | 先 `ananas/status/{objectid}?k={fid}&flag=normal` 拿 `duration`，再打 `multimedia/log`；全程 `limit_rate()` | 心跳前必须先取真实时长；全链路限速 |
| SuperAutoStudy | Java 云平台（Spring Boot + Dubbo + MQ） | 多级倍速 + 章节测验，交卷打 `/mooc-ans/work/addStudentWorkNewWeb`，`status=true && msg=success` 才算成功 | 交卷成功的判定口径；章节测验与作业同源（`mooc2/work/dowork`） |
| [npm: chaoxing](https://www.npmjs.com/package/chaoxing/v/1.3.9) | Playwright 多账号沙盒 | 每账号独立 Cookie/Cache/Profile | 账号隔离的思路（我们退化成 `cookies_<name>.json` + 独立 state 目录） |
| [flutter_chaoxing](https://pub.dev/packages/flutter_chaoxing) | 协议 + 客户端逆向 | 三套签名（cxsign / signToken / passport2）逐字节移植，附滑块求解 | **签名族必须分离，不能混用**：我们拆成 `WORK_ENC_SALT` / `CXSIGN_SECRET` / `OTHERINFO_*` 三组常量 |

## 关键结论

1. **服务端按任务点去重**：同一任务点 60s 内的重复提交不累计时长（多个项目独立验证过）。
   所以"快速刷完"的正解是**放大单次上报跨度**，不是提高请求频率——后者纯属浪费请求。
2. **必须带 Referer**：`ananas/status` 和 `multimedia/log` 都校验课程上下文的 Referer，
   裸请求直接 403。
3. **交卷是两段式**：`/work/validate` 校验时间/次数，`addStudentWorkNewWeb` 才是真提交。
   只打后者会被判非法提交。
4. **章节测验可能只有一次机会**：交卷前必须确认剩余次数，否则一次答错就锁死。
5. **页面 hidden 字段要整体回传**：超星改过字段名，只拼 `answer*` 会丢参数。
   cxrush 的做法是把整页 hidden 收进 `Quiz.form_fields`，交卷时全量带上再覆盖答案。

## 没抄的部分

- 不用 Playwright：单账号场景下浏览器只带来 20 倍的开销，没有对应收益。
- 不做云端多租户：M5 的多账号队列用进程内 asyncio + 文件锁就够，先不上 MQ。
