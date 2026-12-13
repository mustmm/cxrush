# 进度交接（2026-12-14 更新）

下次开工先读这一页。协议层细节见 [`protocol.md`](protocol.md) 与
[`protocol-zhs.md`](protocol-zhs.md)，测验网关见 [`exam-api.md`](exam-api.md)，
调研结论见 [`prior-art.md`](prior-art.md)。

> **2026-12-14 收尾：知到 C语言程序设计 全量刷完**
> - 视频节点 **74 / 74 全部 100%**。最后一轮 `zhs watch` 单跑 62 个任务点：
>   内容总时长 **7.52 小时 → 实际 65 分钟，平均 6.9x**，期间自动提交弹题 **71 次**。
> - 日志里 3 条「失败」都是 `code -12 需要弹出滑块验证` 的瞬时拦截，不是协议错误；
>   人工过一次滑块后脚本自动续跑，最终复核无剩余任务点。
> - 结论：知到侧的瓶颈已经从「协议」变成「平台风控节奏」——
>   `--workers 1` + `--speed 8` 是目前最稳的组合，撞滑块就人工放行一次。
> - 单元测验：10 章里 7 章 ≥90（4 章满分），第二章 75、第四章 80、第八章 85；
>   再提分需要平台侧「申请重做」生成新卷，属于产品限制而非实现缺陷。
>
> **2026-12-14 追加：知到 / 智慧树这条线已经打通**
> - 新包 `cxrush/zhs/`（session / crypto / api / models / engine / cli），命令挂在 `cxrush zhs ...`：
>   `status` / `courses` / `videos` / `popups` / `watch`。
> - 加密：AES-CBC/PKCS7 的 `secretStr`，`watchPoint` 与 `playingEncrypt` 逐字节复刻；
>   真账号实测 433s 视频 53s 刷完（8.1x）、372s→54s（6.8x）、452s→84s（5.4x）。
> - 弹题：答案由服务端 `lessonPopupExam` 下发（`result == "1"` 的选项），不猜、不调模型。
> - 两个必修坑：① Cookie 必须**按域存放**（v2 `domains` 结构），扁平化 → 所有 POST 500 空体；
>   ② 知到按账号统计播放窗口，`--workers` 必须 1，>1 直接 `code -10 疑是多窗口观看`。
>   Cookie 可自动导入：`python tools/zhs_cookie_from_cdp.py --port 9222`。
> - 知到尚未覆盖：讨论 / 签到 / 非视频任务点；章节测验已可用 `tools/zhs_exam.py` 协议作答
>   （网关与风控细节见 `exam-api.md`）。
>
> **2026-12-14 追加：网络受限时的推送方式**
> 本机到 `github.com:443` 的 git 传输被重置（`api.github.com` 正常），
> 这一版是用 Git Data API 推的：远端 `main` 的 tree 与本地 `main` 的 tree 完全一致
> （逐文件 sha1 校验过），只有提交签名（作者时间）不同，所以 sha 不同。
> 等传输恢复后执行一次 `git fetch --force origin && git reset --hard origin/main` 即可对齐，
> 之后照常 `git push`。


> **2026-12-03 追加**
> - 通用化改造：`cxrush setup` / `config.py` / GUI 设置面板 / `.env.example` / MIT LICENSE / 新手使用说明。
> - 文档·PPT 任务点：`/mooc-ans/job/document` 一把过，大学语文 33/33 全绿。
> - 登录简化：手机号 + 密码直连 `passport2/fanyalogin`（AES 加密），免抓 Cookie；验证码场景可切浏览器登录自动读取。
> - 安装简化：`install.bat`（自动找/装 Python + 建 venv + 装依赖）+ `start.bat`（一键起控制台）。
> 仓库里没有任何个人账号痕迹；本文件保留的是「开发侧事实」，可以随仓库一起公开。

## 一、已经跑通并验证过的

| 能力 | 状态 | 证据 |
| --- | --- | --- |
| 登录：手机号+密码直连 | ✅ | 错误口令返回站点原文「账号密码错误，请重新输入…」；GUI 与 CLI 均通 |
| 登录：浏览器自动读取 | ✅ | 独立 profile 起 Edge/Chrome + CDP `Network.getAllCookies`，抓到 `_uid` 即落盘 |
| 登录：贴 Cookie | ✅ | 老办法保留，作为兜底 |
| 课程/章节/任务点解析 | ✅ | `toOld(...)` 抽章节、cards 的 `mArg` 抽附件 |
| 视频心跳上报（含 enc 签名） | ✅ | enc 公式逆向完成，真实样本全命中 |
| 音频任务点（`dtype=Audio`） | ✅ | 大学英语 10 个 mp3 各 1~5 拍过 |
| 无 jobid 附件（`jobid=<aid>`） | ✅ | 大学语文 4 个视频第 5 拍过 |
| 文档 / PPT 任务点 | ✅ | `/mooc-ans/job/document`，大学语文 4 个 PPT 一次补完，目录 28/33 → 33/33 |
| 章节测验纯协议全链路 | ✅ | 大学语文 11 卷实交：100×8、90、75、69.2 |
| 字体混淆反解 | ✅ | ~95%，够模型读懂 |
| 题库回收（已批阅页 / 正确答案） | ✅ | 累计 281 题 |
| LLM 答题（DeepSeek） | ✅ | `.env` 已配 |
| 本地 Web 控制台 `cxrush gui` | ✅ | 课程/进度/一键跑/实时日志，测试 21 个通过 |
| 一键安装（无 Python 机器） | ✅ | `install.ps1` 静默装 3.12 per-user，实测 python+pip 可用 |

## 二、两条判据/速度的硬事实（别再搞错）

1. **完成只认 cards 的 `isPassed`。**
   - 心跳响应里的 `isPassed` 是假的（满播放到片尾也可能 false）；`job: true` 只表示「任务点已下发」，**不是完成**。
   - 曾经因为 `finished = isPassed or job` 把 171 个任务点全判成已完成，白跑一整轮。
2. **速度旋钮是「拍间隔」，而且按课程分化。**
   - 服务端每拍最多只认 60s 进度，`jump` 调大（120/300）会被削回 60。
   - 合作的课：1.5~5s 一拍能到 11~25×（语文实测 608s 视频 53s 过、884s 视频 34.5s 过）。
   - 敌对的课：高数 1.5s 一拍被压到约 1.2×（比实时还慢），30s 一拍才有 2.6×。
   - 所以：**语文/英语用 5s，高数用 30s**，跑不动就调大间隔，别反过来。
   - 天花板是 `_pace()` 的 `min_interval`（`CXRUSH_MIN_INTERVAL`，默认 0.4s）——并行时所有线程共用一把锁。

## 三、当前缺口（按优先级）

1. **高数 8 个任务点打不动**：`737/630/954/752/618/645/663/957`，服务端 `playTime` 恒为 0，跑十分钟一拍都记不上。怀疑上一轮 1.5s/拍 洪泛把它们打进临时降权名单（或同一 objectId 被排了两遍）。对策：隔一段时间用 `--parallel 2 --interval 30` 单独重试；仍不动就等冷却。
2. **电子书（insertbook）任务点**：`/mooc-ans/job/document` 与 `/job/book` 都返回 `illegal params`，`/job/{audio,video}` 是 404。暂时标 `TaskKind.READ` 跳过（生死场里有 1 个）。
3. **连线题/排序题/多空填空**：答案格式已考古清楚（见下），但还没在代码里实现——现有的 `A||B||C` 形态会判 0 分。
4. **考试（exam）入口**：未做（与章节测验同源、入口不同）。
5. 高数 `1216692021/1216692022` 等空章节会抛 `EmptyChapter`，现在按 info 跳过（不是 bug）。
6. **尚未上传 GitHub**：等用户审阅通过后 `git init` + push（用户 m02711 明确要求先审阅）。

## 四、连线题答案格式（已破解，待实现）

页面 JS：`JSON.parse($("#answer<qid>").val())`，数组元素必须有 `content`，构造方式是
`{"name": 序号, "content": 选项字母}` 按 `name` 升序，最后 `JSON.stringify`。
即 `[{"name":1,"content":"A"},{"name":2,"content":"B"},…]`。

题型对照：`0` 单选 / `1` 多选 / `3` 判断（`true|false`）/ `11` 连线 / `20` 共用选项 /
`13` 排序（纯值）/ `12` 投票 / `2·9·10` 填空（每空 `answerEditor<qid><j>` + `tiankongsize<qid>`）/
`14·15·16·19` 完型·阅读·综合·听力（`answer_array[0]` 里 `{itemId:{answer,type}}`）/ `17` 程序题。

## 五、下次开工的最短路径

普通用户视角：双击 `install.bat` → 双击 `start.bat` → 网页里填手机号密码。

开发机（本仓库当前状态）：

```powershell
cd <项目目录>
$env:PYTHONIOENCODING="utf-8"
$env:CXRUSH_HOME="<项目目录>\.state"
.\.venv\Scripts\python.exe -m cxrush.cli gui      # 浏览器里点就行
```

命令行等价：

```powershell
.\.venv\Scripts\python.exe -m cxrush.cli video 大学语文 --parallel 8 --interval 5
.\.venv\Scripts\python.exe -m cxrush.cli video 高等数学 --parallel 8 --interval 30
.\.venv\Scripts\python.exe -m cxrush.cli doc 大学语文
.\.venv\Scripts\python.exe -m cxrush.cli quiz 大学语文
```

## 六、踩过的坑（别再踩）

- 改源码只用 `write`/`edit` 工具；用 PowerShell `Set-Content` 重写 Python 文件会写成 GBK，中文全毁且不可逆。
- PowerShell 用 `>` 重定向 JSON 会写成 UTF-16LE；脚本自己要 `open(..., encoding="utf-8")`。
- `otherInfo` 里的 `&courseId=` 是独立 query 参数，必须 `split("&")[0]`，否则 403。
- 心跳 Referer 必须是 cards iframe 的 URL，不能是 studentstudy 页。
- 作业节点：`jobid` 只在顶层有值时才传，否则留空、只传 `originJobId=work-<hex>`；乱填会 403。
- 交卷 body 必须带 `answerwqbid`（题目 id 全量、逗号结尾）+ URL 追加 `version=1&ua=pc&formType=post&saveStatus=1`。
- `span.scoreNum` 是单题得分，总分看 `span.achievement i`。
- 写 `~/.cxrush` 会被 ACL 挡住，所有写盘走 `CXRUSH_HOME`。
- 空章节判定只能看正文「暂无内容」；`mArg = ""` 在正常页面里也有一句，拿它判定会误杀全部章节。
- GUI 同一时刻只允许一个作业：服务端对同账号并发上报敏感，别在 GUI 之外再并行开 CLI。
