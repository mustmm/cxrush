# cxrush

> ## 总觉得时间不够用？cxrush 来帮你减轻学业压力，提高学习效率！

超星学习通（chaoxing）、知到 / 智慧树（zhihuishu）课程任务自动化 —— **协议直连，不依赖浏览器**。

填上自己的账号，就能把网课视频、文档/PPT 任务点刷完，把章节测验做完；
全过程在一个本地网页控制台里看得见、点得动、随时能停。

```
学习通：课程列表 ──▶ 视频任务点（并行心跳推进，实时进度）
                 ├─▶ 文档 / PPT 任务点（直接标记已读）
                 └─▶ 章节测验（题库 → 模型 → 二次校验，自动交卷并回读分数）

知到：  课程列表 ──▶ 视频任务点（分段上报学时，弹题按服务端答案作答）
```

### 支持平台

| 平台 | 视频 / 音频 | 文档 / PPT | 章节测验 | 中途弹题 | 入口 |
| --- | --- | --- | --- | --- | --- |
| 超星学习通 | ✅ | ✅ | ✅ | — | `cxrush ...` / 控制台 |
| 知到 / 智慧树 | ✅ | — | — | ✅ | `cxrush zhs ...` |

知到这条线只做"刷学时"：视频分段上报、进度可核验、弹题自动作答
（答案由服务端下发，不猜、不调模型）。详细协议见 [`docs/protocol-zhs.md`](docs/protocol-zhs.md)。

> ⚠️ **使用前请务必阅读文末的[免责声明](#免责声明--disclaimer)。** 本项目只做协议层技术研究，
> 不接受代刷、不收费、不代表任何平台，使用后果由使用者自行承担。

## 特性

- **视频任务点**：协议层直连心跳接口，并行推进多个任务点，不播放视频，也不受播放器限制
- **文档 / PPT 任务点**：直接调完成接口标记已读，秒过
- **章节测验**：自动解析题目（含字体混淆还原）、作答、两段式交卷、回读分数，答对的题自动进题库
- **知到单元测验**：题干里的 C 代码直接本机编译执行、拿真实输出对选项，跑不了的才交给大模型
- **三级答题**：本地题库命中 → 大模型作答 → 客观题二次校验，冲突题再问一遍
- **登录简单**：手机号 + 密码直接登录，不需要自己抓 Cookie；被要求验证码时可以改用浏览器登录
- **Web 控制台**：本地网页界面，看进度、调参数、看实时日志、一键开始/取消
- **断点续跑**：进度落库，中断后重跑只做没做完的

## 安装（Windows，无需懂编程）

下载仓库压缩包并解压，**双击 `install.bat`**。它会自己找 Python；找不到就静默安装一个
**当前用户版官方 Python**（不需要管理员权限，也不改系统设置），然后建 `.venv`、装依赖、跑自检。

装完后**双击 `start.bat`**，浏览器会自动打开 `http://127.0.0.1:8899`。

手动安装（已经装了 Python 3.10+ 的人）：

```bash
python -m venv .venv
.venv\Scripts\activate           # macOS/Linux：source .venv/bin/activate
pip install -e .
cxrush gui
```

## 配置

打开控制台后点右上角**设置**，填两样东西：

1. **学习通手机号 + 密码** → 点「登录」。密码只发给超星登录接口，不会存到本机。
   被要求图形验证码、或者想扫码时，点「用浏览器登录」——会开一个独立浏览器窗口，
   你在里面登录完，这边自动读取登录态。
2. **模型 API Key**（可留空）→ 任意 OpenAI 兼容接口都行，默认 DeepSeek
   （`https://api.deepseek.com/v1`）。留空也能用，只是新题只能靠题库里已有的答案。

命令行等价：

```bash
cxrush setup                      # 交互式：手机号密码 + 模型
cxrush login -u 手机号             # 只登录
cxrush login --browser            # 用浏览器登录（验证码/扫码时）
cxrush doctor                     # 自检
```

配置和数据都存在本机（默认 `~/.cxrush`，可用环境变量 `CXRUSH_HOME` 改），不会上传到任何地方。

## 使用

控制台里：左边选课程 → 右侧看进度 → 调好并行数/拍间隔 → 点「开始刷任务点」或「开始做测验」，
下面是实时日志，随时可以取消。

命令行等价用法：

```bash
cxrush video 高等数学 --parallel 8 --interval 30   # 视频 + 文档任务点
cxrush doc 大学语文                                # 只刷文档/PPT
cxrush quiz 大学语文                                # 做测验
cxrush run 高等数学                                 # 全都要
cxrush bank list                                   # 查看题库
```

`--interval` 是每拍之间的间隔秒数，**它决定速度**：服务端每拍最多只认 60 秒进度，
所以间隔越小越快；但间隔过小会让个别课程（例如高数）把你当成异常流量，进度反而被丢弃，
那种情况把它调回 20~30 秒。

### 知到 / 智慧树

知到用的是另一套账号体系（Cookie `jt-cas`）和另一套加密，所以命令单独挂在 `zhs` 下面：

```bash
cxrush zhs login --browser               # 开一个独立窗口，登录完自动读取 Cookie（推荐）
cxrush zhs login --open                  # 打开知到登录页，登录后把 Cookie 整串粘回来
cxrush zhs login --cookie "jt-cas=...; CASLOGIN=..."
cxrush zhs status                        # 看当前 Cookie 是谁
cxrush zhs courses                       # 列出课程
cxrush zhs videos "C语言程序设计"        # 看每个视频任务点的进度
cxrush zhs popups "C语言程序设计"        # 只看哪些视频有弹题、弹在第几秒
cxrush zhs watch "C语言程序设计" --speed 8 --workers 1
```

`--speed` 决定上报间隔（10 秒一段 ÷ speed），实测能到 5.4–8.1 倍速；
`--workers` **必须保持 1**：知到按账号统计"同时播放的窗口数"，并发 >1 会直接返回
`code -10 疑是多窗口观看`，重试无用。
弹题默认自动作答（答案取服务端下发的正确选项），加 `--no-popups` 可关。

Cookie 存在 `~/.cxrush/cookies_zhs.json`，和学习通的登录态互不覆盖，
多账号加 `--name 另一个名字`。知到的 Cookie **必须按域名分开存**：扁平成一串会被
阿里云 WAF 拦成 `500` 空响应（所有 `POST` 都失败，`GET` 却正常），
所以文件是 `{"version":2,"domains":{...}}` 结构；已经登录过浏览器的话，
也可以直接从调试端口导入：`python tools/zhs_cookie_from_cdp.py --port 9222`。

### 知到作业 / 单元测验

知到的单元测验也能协议作答：解析题干（含 HTML 转义还原）→ **能真跑的先真跑**
（题干带代码就用本机 gcc 编译执行，拿真实输出对选项）→ 剩下交给大模型 →
按「选项原文」匹配提交（页面明确随机打乱选项顺序，按字母存答案必错）。

```bash
# 只做演练，不提交（预览每题用了哪条路径、算出什么）
python tools/zhs_exam.py --course "C语言程序设计" --exam 第八章 --dry-run
# 正式提交并回读分数
python tools/zhs_exam.py --course "C语言程序设计" --exam 第八章
```

实测（2026-12，某校 10 章单元测验）：7 章 ≥90 分，其中 4 章满分；剩下 3 章 75–85 分。
失败时的两条硬约束写在 `docs/exam-api.md`：**风控滑块**（`滑块验证未通过，不能答题`，
人工过一次后可短时批量提交）和**重做次数**（新卷只能由页面「申请重做」生成）。

## 命令行一览

| 命令 | 说明 |
|---|---|
| `setup` | 交互式配置登录态与模型 |
| `login` | 登录（手机号密码 / 浏览器 / 直接贴 Cookie） |
| `doctor` | 自检配置与登录态 |
| `courses` / `chapters` | 列课程 / 列章节 |
| `video <课程>` | 刷视频（并顺带刷文档）任务点 |
| `doc <课程>` | 只刷文档 / PPT 任务点 |
| `quiz <课程>` | 做章节测验 |
| `run <课程>` | 全部任务点 + 测验 |
| `gui` | 本地网页控制台 |
| `bank list` / `bank import` | 查看 / 导入题库 |
| `status` | 进度与题库统计 |
| `zhs login` / `zhs status` | 知到：保存 Cookie / 查看登录态 |
| `zhs courses` / `zhs videos` | 知到：列课程 / 列视频任务点 |
| `zhs popups` | 知到：查看弹题位置 |
| `zhs watch <课程>` | 知到：刷视频学时（自动答弹题） |

## 工作原理（想改协议时看）

签名、端点、坑位全部记在 [`docs/protocol.md`](docs/protocol.md)，包括：

- 视频心跳 `enc` 的 md5 模板与盐值
- 没有 `jobid` 的附件为什么要用 `aid` 顶上
- 音频任务点为什么要用 `dtype=Audio`
- 文档 / PPT 任务点用一个 GET 就能标记已读（`/mooc-ans/job/document`）
- 作业节点 hex workId → 数值 workId 的三跳
- 交卷为什么必须带 `answerwqbid`（尾逗号）
- 字体混淆的还原思路，以及各题型的答案格式

知到那条线的协议单独记在 [`docs/protocol-zhs.md`](docs/protocol-zhs.md)：AES-CBC 密钥与 IV、
`secretStr` 封装、`ewssw`/`sdsew` 两个混淆字段的生成算法、弹题三连（取点 → 取题 → 交卷）。

目录结构：

```
cxrush/
  cli.py          命令行入口
  config.py       配置读写（登录态 / .env）
  login.py        登录（AES 加密直连 / 浏览器自动读取）
  session.py      会话、限速、重试
  api/            课程、视频、文档、测验四个协议层
  engine/         心跳序列、并行调度、编排
  answer/         题库、模型、三级解析
  web.py + webui/ 本地控制台
  font.py         题干字体反混淆
```

## 已知边界

- 学习通与知到（智慧树）都支持：视频/音频、文档/PPT、章节测验
- 学习通里 **电子书（insertbook）** 节点还没找到完成接口，会跳过
- 连线题、排序题的答案格式已摸清但尚未实现，这类题会留空
- 考试（exam，正式考试）入口未做
- 知到只覆盖 `studyvideoh5`（共享课/慕课）那类课程的视频学时、弹题与单元测验；
  讨论、签到、翻转课暂未覆盖
- 知到单元测验有两道平台侧硬门槛：**风控滑块**（需人工过一次，之后可短时批量提交）
  和**重做次数**（新卷只能由页面「申请重做」生成）；答案质量受题干质量与代码可跑性影响
- 依赖页面结构：平台改版后可能需要重新抓包更新 `docs/protocol.md` / `docs/exam-api.md`

## 使用须知

- 只用于自己账号的学习任务管理，请遵守你所在课程的考核要求
- 账号安全自己负责：登录态等价于登录凭证，别外传，也别提交进 Git

## 文档

- [`docs/使用说明.md`](docs/使用说明.md) —— 完全没写过代码的人也能照做的上手指南
- [`docs/protocol.md`](docs/protocol.md) —— 学习通协议笔记（端点点位、签名、坑位）
- [`docs/protocol-zhs.md`](docs/protocol-zhs.md) —— 知到协议笔记（加密、上报、弹题）
- [`docs/exam-api.md`](docs/exam-api.md) —— 知到作业/单元测验协议笔记（网关、加密、风控）
- [`docs/status.md`](docs/status.md) —— 开发进度交接（做到哪、还差什么）

![控制台](docs/gui.png)

---

# 免责声明 / Disclaimer

> **请在使用前完整阅读本节。下载、克隆、安装、运行或在本项目基础上修改，均视为你已阅读、
> 理解并同意以下全部内容。如果你不同意其中任何一条，请立即停止使用并删除本项目的全部副本。**

**作者的立场：**

- 作者**支持并遵守**中华人民共和国法律法规，以及任何学校、教育机构依法制定的规章制度与学术规范。
- 作者**反对一切不正当的学业投机取巧、弄虚作假、代学代考行为**，不认同把学习任务外包给工具的做法。
- 作者**希望大家认真、积极地学习**，真正把知识学到手 —— 一门课的价值在课堂与思考里，而不是在进度条上。
- 本项目**仅作为作者个人在技术学习过程中的一次协议研究与工程练习**（HTTP 接口、签名算法、
  前端混淆、自动化调度），**作者本人并未将其用于任何真实课程，也没有在实际学习中用它替代
  任何学习环节**，项目内所有示例均为自建测试数据。
- 如果任何人（包括学校、教师、平台或权利人）认为本项目存在违反规定之处，**欢迎随时联系作者，
  作者将无条件删除**相关代码、文档乃至整个仓库（详见后文第六节）。

## 一、项目性质

1. 本项目是**个人技术学习与协议研究项目**，目的是研究 HTTP 接口、签名算法、前端混淆与自动化调度
   等通用技术，代码全部开源，供学习、研究与技术交流使用。
2. 本项目**不是**超星学习通（chaoxing）、超星集团、任何高校或教育机构的官方产品，与其**无任何隶属、
   合作、授权或代理关系**；文中出现的平台名称、接口地址、界面元素仅用于技术说明与技术兼容，
   相关商标、著作权归各自权利人所有。
3. 本项目**不提供**任何代刷课、代考试、代写作业、账号出租出售、成绩代查等服务，**不收取任何费用**，
   没有服务器、没有后台、没有用户数据收集，作者不从本项目获取任何经济利益。
4. 作者对使用者的具体使用行为**不知情、不参与、不控制、不获益**。本仓库不针对任何特定个人、组织
   或平台，也不包含任何规避他人安全机制、破坏他人系统正常运行的专门技术指导；所有代码仅作为
   通用技术的学习材料公开发布。

## 二、允许与禁止的使用方式

**允许**：在你**本人账号、本人已注册课程**范围内，用于个人的学习进度管理、时间安排与自动化实验；
在本地环境阅读、修改、调试代码用于技术学习。

**明确禁止**：

1. 代替**他人**刷课、刷题、交卷，或接受他人委托、雇佣、付费进行上述操作；
2. 以**收费**（含变相收费：卖课、卖账号、卖服务、拉群引流、捆绑销售）为目的使用或分发本项目；
3. 批量注册、批量接管账号，倒卖账号、Cookie、登录凭证或答题数据；
4. 用于规避考试监控、人脸识别、防作弊机制，或伪造学习记录用于奖学金、评优、学位申请、
   学时认定、职业资格等任何形式的申报与证明；
5. 攻击、扫描、压力测试超星或其他任何系统，或对其服务造成干扰、破坏；
6. 违反你所在学校/单位的学生守则、学术规范、课程考核要求或任何适用的法律法规。

## 三、风险与责任承担

1. 使用本项目可能违反你就读学校/单位的管理规定与课程考核要求，可能导致**成绩作废、课程重修、
   纪律处分**等后果；也可能触及与网络安全、数据安全、个人信息保护、著作权、公平竞争以及计算机
   信息系统安全等相关的法律法规（此处不逐一列举，具体以你所在地现行规定为准）。是否使用、如何使用，
   由使用者自行判断并自行承担后果。
2. **上述一切风险与后果由使用者本人独立承担。** 作者不鼓励、不建议、不授权任何人将本项目用于
   上述禁止用途，也不对任何使用者的行为承担任何形式的责任。
3. 本项目按**「现状」（AS IS）**提供，不附带任何明示或默示的担保，包括但不限于适销性、
   特定用途适用性、无侵权、无错误、不中断、结果准确性等担保。
4. 在法律允许的最大范围内，作者**不对**因使用或无法使用本项目而产生的任何直接、间接、附带、
   特殊、惩罚性或后果性损失承担责任，包括但不限于：账号被封禁或限制、学习记录或成绩异常、
   数据丢失、设备损坏、学业或职业损失、纪律处分、行政或刑事责任、第三方索赔、律师费与诉讼费用。
5. 使用者应自行评估风险并自行决定是否使用；**如果你不能接受上述任何一项风险，请不要使用本项目。**

## 四、数据处理与隐私

1. 本项目**完全在本地运行**：登录态、题库、进度、配置全部保存在你自己的电脑上
   （默认 `~/.cxrush`），作者无法访问，也不存在任何上传、遥测、埋点或远程日志。
2. 你的账号密码仅用于向超星登录接口换取登录态，**不会写入磁盘**；登录态 Cookie 保存在本机，
   等价于登录凭证，请勿外传、勿提交到 Git、勿在截图或直播中暴露。
3. 若你配置了第三方大模型接口（如 DeepSeek），题目文本会发送给该服务商，请自行阅读并遵守
   其服务条款与隐私政策；作者不参与、不控制该过程。

## 五、第三方与合规

1. 使用本项目即表示你承诺：遵守超星学习通的服务条款与用户协议，遵守你所在学校的规章制度，
   并自行承担由此产生的全部责任。
2. 本项目不包含、不分发任何受版权保护的课程内容、题库数据或平台私有资源；示例数据均为
   测试用途的占位内容。

## 六、权利通知与删除承诺（重要）

1. 作者**无意**侵犯任何个人、机构或权利人的合法权益，也**无意**干扰任何平台的正常运营。
   本项目的全部内容仅出于技术学习与交流目的，不针对任何特定对象。
2. 若任何个人、机构或权利人认为本项目（包括其中任何代码、文档、截图、示例数据或措辞）
   存在不当之处、侵犯其合法权益，或认为本项目不应继续公开，**请通过邮件 `2543338617@qq.com`
   联系作者**（也可以通过仓库 issue 或任何能联系到作者的方式）。无需提供复杂证明材料，
   只需说明大致原因与涉及位置即可。
3. 作者承诺：收到上述告知后，将在合理时间内（通常不超过 72 小时）**无条件删除、修改或下架**
   相关代码与文档；必要时可**删除整个仓库或转为私有**。作者不会要求告知方承担任何说明义务、
   举证义务或法律责任，也不会就删除行为向任何人主张权利。
4. 作者同时保留在**未收到任何通知**的情况下，自行判断并随时删除、修改、下架本项目全部或
   部分内容的权利。本项目的公开存在不构成对任何行为的持续许可或默许。
5. 若本项目因任何原因被删除、下架或停止维护，本声明继续有效，并继续约束此前发生的一切使用行为。

## 七、使用者承诺与责任隔离

1. 使用者承诺：不将本项目用于任何违法、违规或违反校规的用途；不以本项目向他人提供有偿服务；
   不向他人转售、出租、出借本项目或其修改版本；不以本项目名义对外宣称获得作者授权或背书。
2. 因使用者违反本声明或适用规定而引起的任何第三方主张、投诉、索赔、处罚或诉讼，由**使用者
   自行应对并承担全部责任**；使用者应使作者免受由此产生的任何损失（包括合理的律师费与处理成本）。
3. 使用者**不得删除、隐藏或修改本声明**后继续分发本项目或其衍生版本。
4. 作者没有义务审查、监控或干预任何使用者的行为，也未从中获得任何对价；任何使用者与第三方之间
   的纠纷，与作者无关。

## 八、条款效力

1. 本声明适用于中华人民共和国境内（为本声明之目的，不含香港、澳门特别行政区与台湾地区）
   的法律语境；境外使用者还应遵守其所在地法律。
2. 若本声明任何条款被认定为无效或不可执行，该条款将在最小必要范围内被限制或删除，
   其余条款继续有效。
3. 作者保留随时修改本声明与项目内容的权利，修改后自仓库更新之时起生效，不另行通知。
   若修改后你继续使用，视为接受修改后的声明。

---

# English

> ## Always short on time? cxrush helps lighten your academic workload and study more efficiently!

**cxrush** automates coursework tasks on Chaoxing / 学习通 (Xuexitong) and Zhihuishu / 知到
by talking to the platforms' own HTTP endpoints directly — **no browser automation, no video playback**.

Log in with your own account, and cxrush will finish video task points, document/PPT
task points and chapter quizzes for you, while a local web console shows live progress and lets you stop
at any time.

```
Chaoxing:  Course list ──▶ Video task points (parallel heartbeat, live progress)
                        ├─▶ Document / PPT task points (marked as read instantly)
                        └─▶ Chapter quizzes (bank → LLM → cross-check → submit → read score back)

Zhihuishu: Course list ──▶ Video task points (study-time chunks, pop-up quiz auto-answered)
```

### Supported platforms

| Platform | Video / audio | Document / PPT | Chapter quiz | In-video pop-up quiz | Entry |
| --- | --- | --- | --- | --- | --- |
| Chaoxing (学习通) | ✅ | ✅ | ✅ | — | `cxrush ...` / web console |
| Zhihuishu (知到) | ✅ | — | — | ✅ | `cxrush zhs ...` |

The Zhihuishu side covers study-time only: chunked reporting, server-side progress verification,
and pop-up quizzes answered from the correct options the server itself returns.
Protocol details: [`docs/protocol-zhs.md`](docs/protocol-zhs.md).

> ⚠️ **Read the [Disclaimer](#disclaimer) at the end before use.** This is a protocol-research project.
> It offers no paid service, is not affiliated with any platform, and you are responsible for your own use.

## Features

- **Video task points** — talks to the heartbeat endpoint directly; multiple task points advance in
  parallel; the video is never actually played
- **Document / PPT task points** — one GET marks them as read
- **Chapter quizzes** — parses questions (including the platform's font obfuscation), answers them,
  submits in the required two-step flow, reads the score back, and stores correct answers in a local bank
- **Three-tier answering** — local bank → LLM → second-opinion cross-check for objective questions
- **Easy login** — phone + password directly; if the platform demands a captcha, a one-click
  browser-login fallback reads the session automatically
- **Local web console** — progress, tuning knobs, live log, start/stop
- **Resumable** — progress is persisted; rerunning skips what is already done

## Install (Windows, no coding needed)

Download the repository as a ZIP, extract it, and **double-click `install.bat`**. It locates an existing
Python; if none is found it silently installs a per-user copy of the official Python build (no admin
rights, no system settings touched), then creates `.venv` and installs dependencies.

Then **double-click `start.bat`**; your browser opens `http://127.0.0.1:8899`.

Manual install (if you already have Python 3.10+):

```bash
python -m venv .venv
.venv\Scripts\activate           # macOS/Linux: source .venv/bin/activate
pip install -e .
cxrush gui
```

## Configure

Open the console, click **Settings** (top right) and fill in two things:

1. **Phone number + password** → click “登录” (sign in). The password is sent only to the platform's
   login endpoint and is never written to disk. If a captcha or QR login is required, click
   “用浏览器登录” (browser login): an isolated browser window opens, you log in there, and the session is
   read automatically.
2. **Model API key** (optional) — any OpenAI-compatible endpoint works; DeepSeek
   (`https://api.deepseek.com/v1`) is the default. Without a key everything still works, except that
   unseen questions can only be answered from the local bank.

CLI equivalents:

```bash
cxrush setup                      # interactive: credentials + model
cxrush login -u <phone>           # sign in only
cxrush login --browser            # browser-based sign in (captcha / QR)
cxrush doctor                     # self-check
```

Everything is stored locally (default `~/.cxrush`, override with `CXRUSH_HOME`); nothing is uploaded.

## Usage

In the console: pick a course on the left → watch progress on the right → tune parallelism and beat
interval → click “开始刷任务点” (run task points) or “开始做测验” (run quizzes). The live log is below
and can be cancelled at any time.

CLI equivalents:

```bash
cxrush video "高等数学" --parallel 8 --interval 30   # videos + documents
cxrush doc "大学语文"                               # documents / PPT only
cxrush quiz "大学语文"                               # quizzes
cxrush run "高等数学"                                # everything
cxrush bank list                                   # inspect the answer bank
```

`--interval` is the number of seconds between heartbeats and **is the speed knob**: the server credits at
most 60 seconds of progress per beat, so a smaller interval is faster. Too small an interval makes some
courses (e.g. advanced mathematics) treat you as anomalous traffic and silently drop progress — in that
case raise it back to 20–30 seconds.

### Zhihuishu / 知到

Zhihuishu uses a different account system (cookie `jt-cas`) and a different cipher, so it lives under `zhs`:

```bash
cxrush zhs login --browser             # opens a throwaway profile and reads the cookie once you log in
cxrush zhs login --open                # opens the login page; paste the cookie string afterwards
cxrush zhs login --cookie "jt-cas=...; CASLOGIN=..."
cxrush zhs status
cxrush zhs courses
cxrush zhs videos "C语言程序设计"
cxrush zhs popups "C语言程序设计"      # which videos have pop-up quizzes and at which second
cxrush zhs watch "C语言程序设计" --speed 8 --workers 1
```

`--speed` sets the reporting cadence (a 10-second chunk divided by speed); measured 5.4–8.1×.
Keep `--workers 1`: Zhihuishu counts concurrent playback windows per account, and anything above one
returns `code -10 疑是多窗口观看` (retrying does not help). Pop-up quizzes are auto-answered from the
correct options the server returns; disable with `--no-popups`.

The cookie lives in `~/.cxrush/cookies_zhs.json`, separate from the Chaoxing session; use `--name other`
for a second account. Zhihuishu cookies **must stay split by domain** — flattening them into one string
makes the Aliyun WAF answer every `POST` with an empty `500` (while `GET` still works), so the file uses
`{"version":2,"domains":{...}}`. If you already have a browser session, also import it straight from the
debug port: `python tools/zhs_cookie_from_cdp.py --port 9222`.

### Zhihuishu homework / unit quizzes

Unit quizzes work over the same protocol: parse the stem (HTML unescaped) → **run the C code locally
when the stem contains a program** (gcc, real output matched against the options) → everything else goes
to the model → submit by matching **option text** (the paper shuffles option order every attempt, so
letter-based answers are wrong by construction).

```bash
python tools/zhs_exam.py --course "C语言程序设计" --exam 第八章 --dry-run   # dry run, no submit
python tools/zhs_exam.py --course "C语言程序设计" --exam 第八章            # submit and read the score back
```

Measured on a real 10-chapter course (2026-12): 7 chapters ≥90 (4 of them full marks), the other 3 landed
at 75–85. The two platform-side walls are documented in `docs/exam-api.md`: **the risk-control slider**
(`滑块验证未通过，不能答题` — one manual pass buys a short batch window) and **redo limits** (a new paper
can only be created from the page's “申请重做” dialog).

## CLI reference

| Command | Purpose |
|---|---|
| `setup` | Interactive setup of session + model |
| `login` | Sign in (password / browser / raw cookie) |
| `doctor` | Self-check |
| `courses` / `chapters` | List courses / chapters |
| `video <course>` | Run video (and document) task points |
| `doc <course>` | Run document / PPT task points only |
| `quiz <course>` | Run chapter quizzes |
| `run <course>` | All task points + quizzes |
| `gui` | Local web console |
| `bank list` / `bank import` | Inspect / import the answer bank |
| `status` | Local progress and bank statistics |
| `zhs login` / `zhs status` | Zhihuishu: save cookie / show session |
| `zhs courses` / `zhs videos` | Zhihuishu: list courses / video task points |
| `zhs popups` | Zhihuishu: show pop-up quiz positions |
| `zhs watch <course>` | Zhihuishu: run video study time (auto-answers pop-ups) |

## How it works

Signatures, endpoints and pitfalls are documented in [`docs/protocol.md`](docs/protocol.md): the video
heartbeat `enc` md5 template and salt, why attachments without a `jobid` must fall back to `aid`, why
audio task points require `dtype=Audio`, the single GET that marks document task points as read, the
three-hop resolution from hex work ids to numeric ids, why submissions must include `answerwqbid` with a
trailing comma, and how the font obfuscation is reversed.

The Zhihuishu line is documented separately in [`docs/protocol-zhs.md`](docs/protocol-zhs.md): the
AES-CBC key/IV, the `secretStr` envelope, how the obfuscated `ewssw` / `sdsew` fields are generated, and
the three-step pop-up quiz flow (points → questions → submit).

## Known limitations

- Chaoxing covers video / document / PPT / chapter quizzes; the ebook (`insertbook`) node has no known
  completion endpoint and is skipped
- Matching / ordering question types are understood but not implemented yet — such questions are left blank
- The exam entry point is not implemented
- Zhihuishu covers video study time and pop-up quizzes only; its chapter quizzes, assignments,
  discussions, check-ins and non-video task points are not covered, and only the `studyvideoh5`
  (shared/MOOC) course type is supported today
- Depends on the current page structure: after a platform redesign, fields in `docs/protocol.md` may
  need to be re-captured

## Documentation

- [`docs/使用说明.md`](docs/使用说明.md) — beginner walkthrough (Chinese)
- [`docs/protocol.md`](docs/protocol.md) — Chaoxing protocol notes (endpoints, signatures, pitfalls)
- [`docs/protocol-zhs.md`](docs/protocol-zhs.md) — Zhihuishu protocol notes (cipher, reporting, pop-ups)
- [`docs/status.md`](docs/status.md) — development handover notes

![Console](docs/gui.png)

## Disclaimer

> **Read this section in full before use.** Downloading, cloning, installing, running, or building upon
> this project constitutes your acknowledgement that you have read, understood and accepted everything
> below. If you disagree with any part of it, stop using the project and delete all copies immediately.

**The author's position:**

- The author **supports and complies with** the laws and regulations of the People's Republic of China,
  and with the rules and academic-integrity policies of any school or educational institution.
- The author **opposes all improper academic shortcuts, misrepresentation, ghost-writing and
  proxy-exam taking**, and does not endorse outsourcing coursework to a tool.
- The author **encourages everyone to study seriously and actively** and to genuinely master the
  knowledge — the value of a course lies in the classes and the thinking, not in a progress bar.
- This project is **solely a protocol-research and engineering exercise carried out during the author's
  personal technical learning** (HTTP interfaces, signature algorithms, front-end obfuscation, automation
  scheduling). **The author has never used it for any real course, and has never used it to replace any
  part of actual study**; every sample in the repository is self-made test data.
- If any person (including a school, a teacher, the platform or a rights holder) considers any part of
  this project to violate any rule, **please contact the author at any time and it will be removed
  unconditionally** — code, documentation, or the entire repository (see section 9 below).

1. **Nature of the project.** This is a personal study and protocol-research project, published as open
   source for learning and technical discussion. It is **not** an official product of Chaoxing /
   Xuexitong, Chaoxing Group, any university or any educational institution, and has **no affiliation,
   partnership, authorization or agency relationship** with them. Platform names, endpoints and UI
   elements appear only for technical explanation and compatibility; all trademarks and copyrights belong
   to their respective owners. The project provides **no** paid service, no proxy/ghost-writing service,
   no account trading; it has no server, collects no user data, and yields the author no financial gain.
2. **Permitted use.** Use it only within **your own account and your own enrolled courses**, for personal
   study planning and automation experiments, and read/modify/debug the code locally for learning.
3. **Prohibited use.** You must not: (a) complete coursework for **other people**, whether for payment or
   as a favour; (b) use or distribute the project for **any commercial purpose**, including bundled sales,
   paid access, traffic harvesting or resale; (c) mass-register or mass-take-over accounts, or trade
   accounts, cookies, credentials or answer data; (d) use it to circumvent exam proctoring, face
   verification or anti-cheating measures, or to fabricate study records for scholarships, awards,
   degrees, credit recognition or professional qualifications; (e) attack, scan, stress-test or disrupt
   the platform or any other system; (f) violate your institution's code of conduct, academic integrity
   rules, course requirements or any applicable law.
4. **Risk and responsibility.** Using this project may breach your institution's regulations and course
   requirements, possibly resulting in **invalidated grades, course retakes or disciplinary action**, and
   may implicate laws relating to cybersecurity, data security, personal information, copyright, fair
   competition or the security of computer information systems (not enumerated here; consult the rules in
   force where you live). **All such risks and consequences are borne solely by the user.** The author does
   not encourage, endorse or authorize any prohibited use and accepts no responsibility whatsoever for
   users' conduct. The author has no knowledge of, does not participate in, does not control and gains no
   benefit from any user's specific conduct.
5. **No warranty.** The software is provided **“AS IS”**, without any express or implied warranty,
   including merchantability, fitness for a particular purpose, non-infringement, freedom from errors,
   uninterrupted operation or accuracy of results.
6. **Limitation of liability.** To the maximum extent permitted by law, the author is **not liable** for
   any direct, indirect, incidental, special, punitive or consequential damages arising from the use of,
   or inability to use, this project — including account suspension, abnormal study records or grades,
   data loss, device damage, academic or professional harm, disciplinary action, administrative or
   criminal liability, third-party claims, legal fees and litigation costs. If you cannot accept these
   risks, do not use the project.
7. **Data handling.** The project runs **entirely locally**: credentials, answer bank, progress and
   configuration live on your own machine (default `~/.cxrush`); there is no upload, telemetry or remote
   logging. Your password is used only to exchange for a session and is **never written to disk**; the
   resulting cookies are equivalent to your login credentials — do not share them, commit them, or expose
   them in screenshots or streams. If you configure a third-party LLM endpoint, question text is sent to
   that provider; review and comply with its terms and privacy policy.
8. **Third parties and compliance.** By using the project you agree to comply with the platform's terms
   of service and your institution's regulations, and to bear all resulting responsibility. The project
   contains and distributes no copyrighted course content, question banks or proprietary platform
   resources; all sample data is placeholder content for testing.
9. **Notice and takedown commitment (important).** The author intends **no** infringement and **no**
   interference with any platform's operation; all content exists for technical study and exchange only.
   If any person, organisation or rights holder considers any part of this project (code, documentation,
   screenshots, sample data or wording) inappropriate, infringing, or simply something that should not
   remain public, **please contact the author by email at `2543338617@qq.com`** (or via a repository
   issue, or any channel you can reach the author through). No elaborate proof is required — a brief
   reason and the location are enough. The author undertakes to **remove, amend or delist** the material
   (or the entire repository, which may also be made private) **unconditionally within a reasonable
   time, normally 72 hours**, without asking the notifier for any justification, evidence or liability.
   The author also reserves the right to delete, amend or delist any part of the project at any time,
   with or without notice; public availability is not a continuing permission for any conduct.
10. **User undertakings and separation of responsibility.** Users undertake not to use the project for any
    unlawful purpose or in breach of their institution's rules, not to provide paid services based on it,
    not to resell, rent or lend it, and not to claim authorisation or endorsement by the author. Any
    third-party claim, complaint, penalty or litigation arising from a user's breach of this disclaimer or
    of applicable rules is the **user's sole responsibility**; the user shall hold the author harmless from
    any resulting loss, including reasonable legal costs. Users must not remove, hide or alter this
    disclaimer before further distributing the project or any derivative.
11. **Severability and changes.** If any provision is held invalid or unenforceable, it will be limited or
    removed to the minimum extent necessary and the remaining provisions stay in force. The author may
    revise this disclaimer and the project at any time; revisions take effect when the repository is
    updated, and continued use afterwards constitutes acceptance. This disclaimer survives any deletion or
    delisting of the project and continues to govern all prior use. Users outside mainland China must
    additionally comply with their local laws.

## License

MIT
