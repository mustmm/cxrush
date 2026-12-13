# 知到 / 智慧树协议地图

> 本文只描述接口形状与参数含义，用于本地联调与排错。
> 字段名是抓包得到的**混淆名**（`ewssw` / `sdsew` / `zwsds`），不要"美化"，
> 改了服务端就认不出来。

## 1. 域名与用途

| 域名 | 用途 |
| --- | --- |
| `passport.zhihuishu.com` | 账号登录（密码/扫码/第三方） |
| `onlineservice-api.zhihuishu.com` | 我的课程列表 |
| `studyservice-api.zhihuishu.com/gateway/t/v1` | 学习数据：视频列表、进度、上报、登录用户 |
| `studyservice-api.zhihuishu.com/gateway/t/v1/popupAnswer` | 视频弹题（取题、交卷） |
| `studyservice-api.zhihuishu.com/gateway/f/v1` | 备用网关（学生端账号在 `/t/` 才有 uuid） |
| `studyvideoh5.zhihuishu.com` | 播放页（所有请求的 `Origin` / `Referer` 来源） |

## 1.1 两个必须踩过的坑（2026-12 实测）

**坑一：Cookie 必须按域分开。** 网关按域名各发一套会话：`studyservice-api` 和
`onlineservice-api` 各有自己的 `acw_tc` / `SESSION` / `SERVERID`。把 Cookie 拍平成
`{名字: 值}` 再统一发，会被阿里云 WAF 判成异常客户端，**所有 POST 直接返回 500 且响应体为空**
（GET 还能过，所以很容易误判成"加密算错了"）。

真实表现对照：

| 做法 | 结果 |
| --- | --- |
| 扁平 Cookie（只留名字） | `500`，`len=0` |
| 分域 Cookie（保留 `domain`） | `200`，`{"code":0,"message":"请求成功"}` |

所以 `cookies_zhs.json` 存的是 v2 结构：

```json
{"version": 2, "domains": {"studyservice-api.zhihuishu.com": {"acw_tc": "...", "SESSION": "..."}}}
```

`ZhsSession` 见到 `domains` 就按域下发；只有扁平结构时（用户手粘 Cookie）会同时塞给
`.zhihuishu.com` 和三个 API 域名兜底。要重新抓：`tools/zhs_cookie_from_cdp.py --port <调试端口>`。

**坑二：`/t/` 与 `/f/` 一个给数据一个空。** `login/getLoginUserInfo` 在 `/t/` 下有
`uuid`，在 `/f/` 下返回 `{"uuid": ""}`；老账号反过来。`whoami()` 两个都试，谁有 uuid 用谁。

顺带记两条排除法：`POST` 到一个假参数（`secretStr=x`）会返回
`{"code":-1,"message":"系统发生了不可预期的错误了"}`——说明请求已经打到业务层；
返回 `500` 空体则是根本没进业务层，一律先查 Cookie 分域与请求头。

## 2. 加密

所有 `t/v1`、`f/v1` 接口的请求体都是表单：

```
secretStr=<base64(AES-128-CBC-PKCS7(JSON))>&dateFormate=<毫秒时间戳，可选>
```

| 参数 | 默认值 | 覆盖用的环境变量 |
| --- | --- | --- |
| 视频/学习密钥 | `azp53h0kft7qi78q` | `CXRUSH_ZHS_KEY` |
| 账号密钥（暂未使用） | `7q9oko0vqb3la20r` | `CXRUSH_ZHS_LOGIN_KEY` |
| IV（hex） | `31673371716468346a7662736b623978` | `CXRUSH_ZHS_IV` |

IV 的 hex 解出来就是 ASCII `1g3qqdh4jvbskb9x`；老版本实现直接写这个字符串，
两者等价。

`dateFormate` 只在弹题相关接口上要求"与密文内的同名字段一致"，
上报接口不带它也能过。**服务端不校验这个时间戳的真实性**，所以可以随便填。

验证密文是否正确：`from cxrush.zhs.crypto import decrypt; decrypt(blob)`。

## 3. 调用链（一门课从进入到刷完）

```
getLoginUserInfo            → uuid（上报参数里要用）
queryShareCourseInfo        → courseOpenDtos[].secret = recruitAndCourseId
queryCourse(secret)         → recruitId, courseInfo.courseId
videolist(secret)           → videoChapterDtos[].videoLessons[]（大节）
                              videoLessons[].videoSmallLessons[]（小节）
queryStuyInfo(lessonIds, lessonVideoIds, recruitId)
                            → lesson{id: studyTotalTime, watchState}
                              lv{id: studyTotalTime, watchState}
prelearningNote(...)        → studiedLessonDto.id（= learningTokenId）
                              studiedLessonDto.studyTotalTime（已看秒数）
saveDatabaseIntervalTimeV2  → 上报一段学时
```

### 3.1 请求体示例（逻辑值）

```jsonc
// queryShareCourseInfo —— 空载荷，前端写死了密文
{ "secretStr": "NEuH3llD9woD4DQgu0k6Uvp5yyo8WT84Dq5lU2iPwvgKNatePzJ+vu/4PRaNYy+K",
  "date": "1704217471129" }

// queryCourse / videolist
{ "recruitAndCourseId": "<secret>", "dateFormate": 1703671623000 }

// queryStuyInfo
{ "recruitId": 193745, "lessonIds": [1000309492, ...],
  "lessonVideoIds": [1001248005, ...], "dateFormate": 1703672514000 }

// prelearningNote
{ "ccCourseId": 3431101, "chapterId": 554433, "isApply": 1,
  "lessonId": 1000309492, "lessonVideoId": 1001248005,
  "recruitId": 193745, "videoId": 9001234 }

// saveDatabaseIntervalTimeV2（字段名就是这四个）
{ "ewssw": "0,1,6,6,6,7,7,7,7,7,8,8",
  "sdsew": "4b41424f47…",
  "zwsds": "Nzc4ODk5",           // base64(str(learningTokenId))
  "courseId": 3431101 }
```

### 3.2 `ewssw`（watchPoint）

每段 10 秒，前缀固定 `0,1`，再对这一段覆盖的**每一秒**追加
`round(累计秒数 / 5) + 2`，逗号拼接。累计秒数带历史偏移，
所以第 20–30 秒这段是 `0,1,6,6,6,7,7,7,7,7,8,8`。

### 3.3 `sdsew`（playingEncrypt）

把 10 个值用 `;` 连成字符串，逐字符与 `zzpttjd`（循环取位）异或，
结果转 hex、不足两位补 `0`、取末四位，拼起来：

| 下标 | 含义 |
| --- | --- |
| 0 | `recruitId` |
| 1 | `lessonId`（大节） |
| 2 | `lessonVideoId`（小节，没有则 0） |
| 3 | `videoId` |
| 4 | `chapterId` |
| 5 | `"0"`（studyStatus） |
| 6 | 本段已播秒数（≤10） |
| 7 | 累计已播秒数 |
| 8 | `HH:MM:SS` 播放位置 |
| 9 | `uuid + "zhs"` |

## 4. 视频弹题

```
loadVideoPointerInfo {lessonId, recruitId, courseId, lessonVideoId, dateFormate}
    → data.questionPoint[].{timeSec, questionIds}
lessonPopupExam      {lessonId, questionIds, dateFormate}
    → data.lessonTestQuestionUseInterfaceDtos[].testQuestion
         .questionOptions[] 里带 result="1" 的选项就是正确答案
saveLessonPopupExamSaveAnswer {courseId, recruitId, testQuestionId, isCurrent:"1",
                              lessonId, answer:"11,12", testType:0, dateFormate}
```

也就是说：**知到的弹题答案由服务端下发**，不需要题库也不需要模型。
本项目直接用 `result == "1"` 的选项 id 组装 `answer`。

## 5. 进度判定

`watchState == 1` 或 `studyTotalTime >= videoSec` 才算完成。
上报接口返回的 `message`（常见 `"成功"`）只代表这一段被接收，
**不代表任务点已完成**，所以 `cxrush zhs watch` 结束后会再查一次 `queryStuyInfo` 确认。

## 5.1 风控：同一账号只允许一个播放窗口

`saveDatabaseIntervalTime` 在**同账号并发播放**时返回：

```json
{"code": -10, "message": "疑是多窗口观看", "data": null}
```

它不是限流（重试 8 次照样 -10），而是账号级的"同时播放窗口数"判定，
所以并发必须是 1，提速只能压缩每段的墙钟间隔。实测：

| 任务点 | 时长 | 段数 | 墙钟 | 倍率 |
| --- | --- | --- | --- | --- |
| 文件指针 | 433s | 37 | 53s | 8.1x |
| 基本表达式 / 自增自减 | 372s | 38 | 54s | 6.8x |
| 数据格式化输出 | 452s | 46 | 84s | 5.4x |

被 -10 打断时该任务点这一段作废、但已上报的进度保留，串行重跑即可续上。
（`--workers` 默认 1 就是为此；传 >1 会打印警告。）

## 5.2 顺带一条 CDP 经验

浏览器级 `Network.getAllCookies` 在 Chrome 111+ 常常返回空数组，
要取全量 Cookie 用 `Storage.getCookies`（本项目 `tools/zhs_cookie_from_cdp.py` 里就是这个顺序，
拿不到才退回 `Network.getAllCookies`）。

## 6. 已知边界

- 只覆盖 `studyvideoh5`（共享课/慕课）这一类视频学习；"智慧课程/新形态课程"走另一套页面与接口。
- 章节测验、作业、讨论、签到不在本文范围。
- `queryShareCourseInfo` 的空载荷密文是前端写死的，服务端换密钥时它也会跟着变，
  届时用 `CXRUSH_ZHS_KEY` 覆盖并重新抓一次这个常量。
