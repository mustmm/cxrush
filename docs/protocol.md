# 协议地图

所有 URL 都是路径，host 见 `cxrush/constants.py` 的 `HOST`。
本文件记录**已在真机验证过**的事实，未验证的一律标 ⚠️。

## 登录态

不自己实现账密登录（滑块 + 设备指纹维护成本高）。从浏览器复制 Cookie：

必需：`_uid`（用户 id）、`fid`（机构 id）、`uf`、`_d`、`vc3`、`p_auth_token`、`JSESSIONID`。

写 cookie 的目录在 Windows 上可能被 ACL 拦住，用 `CXRUSH_HOME` 换个可写目录。

## 课程

| 步骤 | 请求 | 说明 |
|---|---|---|
| 课程列表 | `POST {mooc2}/mooc2-ans/visit/courselistdata` | form: `courseType=1&courseFolderId=0&baseEducation=0&superstarClass=0` |
| 章节列表 | `GET {mooc2}/mooc2-ans/mycourse/studentcourse` | `courseId` `clazzid` `cpi` `ut=s` `enc` |

章节**不在** `chapterId=` 属性里，而是每个标题块的 `onclick="toOld('<courseId>','<knowledgeId>','<clazzid>',0)"`。
同一页面里的 `var enc = "..."`、`var cpi = 数字` 是后续所有请求的必需品。

任务点页面（章节卡片）：

```
GET {mooc1}/mooc-ans/knowledge/cards
    ?clazzid=<clazzid>&courseid=<courseId>&knowledgeid=<knowledgeId>
    &num=0&ut=s&cpi=<cpi>&v=2025-0424-1038-3&mooc2=1
    &isMicroCourse=false&editorPreview=0
```

响应是 HTML，真正的数据在 `mArg = ""; try{ mArg = {…} }` 里 —— 注意是 `try{ mArg = {`，
不是第一个 `{`。`mArg.attachments[]` 每个元素就是一个任务点：

```
objectId(32hex) jobid workid type isPassed job aid
property.name  attDuration(秒)  playTime(毫秒!)
otherInfo  attDurationEnc  videoFaceCaptureEnc
```

- `job: true` 只代表「已开始」，`isPassed` 才是完成。
- `playTime` 单位是毫秒，转秒要 `/1000`。
- `attachments[].otherInfo` 是**服务端签发的扫码牌**，形如
  `nodeId_<knowledgeId>-cpi_<cpi>-rt_0.9-ds_1-ff_1-be_0_0-vt_1-v_6-enc_<32hex>`
  而它的值后面常被拼上 `&courseId=<courseId>` —— **那是独立的 query 参数，不能塞进 otherInfo 的值里**，
  否则心跳 403。用 `otherInfo.split("&")[0]` 截断。

## 视频

### 取时长 + dtoken

```
GET {mooc1}/ananas/status/{objectId}?k={fid}&flag=normal
→ {"length":…, "duration":1157, "dtoken":"<32hex>", "screenshot":"…", "mp3":"…"}
```

`dtoken` 每个任务点固定，不逐拍轮换；重复取同一 objectId 拿到的是同一个。

### 心跳（GET，不是 POST）

```
GET {mooc1}/mooc-ans/multimedia/log/a/{cpi}/{dtoken}
    ?clazzId=<clazzid>
    &playingTime=<秒>
    &duration=<秒>
    &clipTime=0_<秒>
    &objectId=<objectId>
    &otherInfo=<见上，截断 & 之后>
    &courseId=<courseId>
    &jobid=<jobid>
    &userid=<uid>
    &isdrag=<0|3|4>
    &view=pc
    &enc=<见下>
    &rt=0.9
    &videoFaceCaptureEnc=<attachments[].videoFaceCaptureEnc>
    &dtype=Video
    &_t=<毫秒时间戳>
    &attDuration=<秒>
    &attDurationEnc=<attachments[].attDurationEnc>
    &courseEngineInfo=false
```

- 路径里的第一段是 **cpi**（课程页的 `cpi`），不是 uid；旧写法 `/{uid}/{clazzid}/{jobid}/{objectid}` 已 404。
- Referer 必须是**章节卡片 iframe 的 URL**（即上面的 `cards?...`），用 `studentstudy` 页会 403。
- `clipTime` 实测恒为 `0_<整段时长>`，不做区间推进。
- `isdrag`：点击起播首拍是 3，普通拍是 0，播到片尾是 4。

### enc 签名（已破解并验证）

```python
enc = md5(f"[{clazzId}][{userid}][{jobid}][{objectId}]"
          f"[{playingTime*1000}][d_yHJ!$pdA~5][{duration*1000}][{clipTime}]").hexdigest()
```

模板串 `[{0}][{1}][{2}][{3}][{4}][{5}][{6}][{7}]` 与盐 `d_yHJ!$pdA~5` 来自播放器 JS 里
`Ext.String.format(...)` 的运行时 hook，不是猜的。实现见 `cxrush/crypto.py:video_enc`。

### 响应与完成判定

```json
{"isPassed": false, "videoTimeLimit": false, "hasJobLimit": false}
```

⚠️ **响应里的 `isPassed` 不可信** —— 让真实播放器把视频播到片尾（`isdrag=4`）它照样返回 false。
唯一可信判据是重新拉 `cards` 看该任务点的 `isPassed`。

⚠️ `cards` 里的 `playTime` 也**不是**进度：它就是「最后一次上报的 playingTime」，
客户端报多少它显示多少，还会随下一次上报回退。不要拿它当完成度。

### 没有 jobid 的附件：jobid 必须填 aid（重要）

有的课程（典型：被老师重新导入过整章的课）附件里**没有 `jobid` 字段，只有 `aid`**：

```
计划写作要求.mp4   aid=2369038252  jobid=None   isPassed=False
启事net(1).mp4    aid=2369038255  jobid=175601612987813  isPassed=True
```

此时心跳如果照旧填 `jobid=`（空串），服务器**照样 200、照样记录 `playTime`，但任务点永远不判完成** ——
表现为「报满了、墙钟跑到 1.6 倍时长、`cards.isPassed` 一直 false」。
把 `jobid` 改成 **`<aid>`**（例如 `jobid=2369038252`）后，第 3~5 拍就返回 `isPassed: true`，`cards` 也同步翻绿。

所以取值规则是：`jobid = property.jobid or attachment.jobid or str(attachment.aid)`。

同理，只有 `aid` 没有 `objectId` 的附件（图片、纯文档）没有心跳通道，不要当视频刷。

## 章节测验

### 定位到作答页（hex → 数值 id）

章节 `cards` 的 attachments 里有一个 `type == "workid"` 的节点：

```json
{"jobid":"work-<32hex>","type":"workid","aid":2369038191,"job":true,
 "enc":"<32hex>","otherInfo":"nodeId_<章节id>-cpi_<cpi>",
 "property":{"workid":"<32hex>","worktype":"workA","mid":"<20位数字>",
             "module":"work","title":"<标题>","jobid":"work-<32hex>"}}
```

`property.workid` 是 hex，**不能直接当 workId 用**。必须走一次跳转把它解析成数值 id：

```
GET {mooc1}/mooc-ans/api/work?api=1
    &workId=<hex>&jobid=work-<hex>&originJobId=work-<hex>
    &needRedirect=true&skipHeader=true
    &knowledgeid=<章节id>&ktoken=<cards.defaults.ktoken>&cpi=<cpi>
    &ut=s&clazzId=<clazzid>&type=&enc=<cards 里该课程的 enc>&utenc=
    &mooc2=1&courseid=<courseId>&userid=<uid>
 → 302 /mooc-ans/workHandle/handle?...
 → 302 /mooc-ans/work/doHomeWorkNew?...&workId=<数值>&workAnswerId=<数值>
 → 200 作答页
```

- 缺 `ktoken` 或缺 `enc` → **403**；缺 `userid` 也会 403。
- 直接拿 hex/mid/aid 拼 `doHomeWorkNew` → 909 字节的「此作业已被老师删除！」。
- `workInfo / getWorkInfo / getWork / queryWork / studentWork / getWorkList / workAnswer` 全部 **404**，别浪费请求。
- 有的测验节点打开来是**已批阅页** `selectWorkQuestionYiPiYue`（交过卷了），那里有「我的答案」和 `.marking_dui/.marking_cuo` 对错标记，正好可以回灌题库。

### 交卷（两段式）

| 步骤 | 请求 | 说明 |
|---|---|---|
| 前置校验 | `GET {mooc1}/mooc-ans/work/validate?classId&courseId&knowledgeId&cpi` | `status` 0 正常 / 1 账号异常 / 2 需验证码 / 3 直接放行 |
| 交卷 | `POST form1.action` | 页面 hidden 全量回传 + 覆盖 `answer<num>` |
| 结果 | `GET <响应里的 url>` | `span.achievement i` 是总分 |

交卷 URL 必须按页面 `version()` 再追加 `?version=1&ua=pc&formType=post&saveStatus=1`。

body 里三样缺一不可，否则回 `{"msg":"无效的参数：code-1！","status":false}`：

- `answer<num>`：每题答案（单选 `A`；多选字母升序 `ABD`；判断 `true`/`false`；填空/简答是文本）
- `answerwqbid`：**全部题目 id 逗号连接、末尾带逗号**（`405528129,405528130,`）
- `pyFlag`（空串）、`enc`（validate 给的值，status=3 时就是空串）

成功响应：`{"msg":"success!","stuStatus":4,"status":true,"url":"/mooc-ans/api/work?..."}`。

### 题干字体混淆

作答页正文用生僻字替换（"李泽厚"→"李岈厚"），靠内嵌 `@font-face{font-family:'font-cxsecret';
src:url('data:application/font-ttf;base64,…')}` 把字形画回来。破解方式：把 TTF 里每个码位渲染成
24×24 灰度图，跟系统字体（simsun/msyh/simhei/Deng）渲染的 GB2312 常用字做余弦最近邻 + 多字体投票，
得到「混淆字 → 真字」映射，缓存到 `CXRUSH_HOME/fontmap_<sha1>.json`。实测 106 个码位、建表约 7 秒、
准确率约 95%，个别形近字会错（器/嚣、认/钬、顶/顸），够模型读懂题意。

### 弹题（视频内弹窗答题）

弹题是播放器在前端到点弹出的层，**走协议直刷不播放视频就不会触发**，因此本项目不需要处理它；
如果哪天要处理，入口是播放器 iframe 的 `ananas/modules/video` 内部的问答上报接口，不是 `multimedia/log`。

## 文档 / PPT 任务点（insertdoc）

这类任务点在 `cards` 里是 `type="document"`、`property.module="insertdoc"`，
**没有 `objectId`、没有 `isPassed`、没有 `playTime`**，只有 `jobid`（部分节点在 `property._jobid`）
和 `jtoken`。想靠视频心跳刷它是不可能的，必须走「文档任务点」通道：

```
GET https://mooc1.chaoxing.com/mooc-ans/job/document
    ?jobid=<jobid>&knowledgeid=<章节id>&courseid=<课程id>&clazzid=<班级id>
    &jtoken=<jtoken>&checkMicroTopic=true&microTopicId=&courseEngineInfo=false
Referer: <cards 地址>
```

成功返回 `{"msg":"添加考核点成功","status":true}`。这个接口是抄 `ananas/ueditor/documentJob.js`
里 `finishJob()` 的（2026-0227 版），参数少、无签名、无 enc。

要点：

- **完成判据**：重新拉 cards，该附件 `job` 从 `true`（待完成）变成空 → 已读完。
  文档类**没有 `isPassed`**，别去找它。
- **不是任务点的文档**：既没有 `jtoken` 也没有 `job` 的附件是老师插在正文里的参考资料
  （比如 `檀君降生.docx`），必须跳过；否则会把它当成待读任务点反复请求。
- **`insertbook`（电子书）** 用同一个接口返回 `{"msg":"illegal params","status":false}`，
  `/job/book`、`/job/audio`、`/job/video` 分别返回同样失败 / 404 → 暂不支持，代码里标 `READ` 跳过。
- 实测效果：大学语文一次性补完 4 个 PPT（`君子之交淡若水23.ppt`、`生死场.pptx`、
  `红高粱(2).pptx`、`实用写作-倡议书.pptx`），课程页目录从 28/33 变成 33/33。

## 文件类任务点（旧记录，已被上面替代）

`.pptx` / `.docx` / `.xls` 的 `attDuration=0`、`objectId` 为空，不能走视频心跳 ——
现在走上面的 `/mooc-ans/job/document`。

## 音频任务点（.mp3 / .wmv 混排的课）

`cards` 里音频节点的 `type` 仍然是 `"video"`，但签名串里带 `ds_d-` 且 `vt_0-v_5`，
`attDuration` / `attDurationEnc` / `videoFaceCaptureEnc` 全是 `null`：

```
otherInfo: nodeId_<章节id>-cpi_<cpi>-rt_d-ds_d-ff_d-vt_0-v_5-enc_<32hex>
attDuration: null   attDurationEnc: null   videoFaceCaptureEnc: null
```

心跳路径不变（`/mooc-ans/multimedia/log/a/{cpi}/{dtoken}`），但 **`dtype` 必须是 `Audio`**，
`attDuration` 用 `ananas/status` 返回的 duration 填、两个 enc 参数留空。
用 `dtype=Video` 报音频 → 200、`playTime` 照记，**但永远不判完成**（和 jobid 为空是同一类坑）。

`cxrush` 里由 `video.dtype_of(task)` 判定：扩展名是音频或签名串含 `ds_d-` → `Audio`。

## 计费规律（实测，重要）

**核心结论：服务端每拍最多只认 60 秒进度，所以「拍间隔」才是唯一的倍速旋钮。**

| 时长 | 拍间隔 | 声称步长 | 通过墙钟 | 等效倍速 |
|---|---|---|---|---|
| 1058s | 5s | +60s | 77s | ~13.7× |
| 884s | 1.2s | +60s | 34.5s | ~25.6× |
| 587s | 15s | +60s | 247s | ~2.4× |
| 568s | 30s | +60s | 221s | ~2.6× |

证据链：

1. **加大步长没用**：`jump=120` / `jump=300` 的心跳，服务端记录的 `playTime`
   只按每拍 +60s 往上走（`claim=240 → server=240`，`claim=480 → server=480` 之后不再涨，
   多发几拍才补一次 60）。所以 `jump` 固定 60 即可，别指望「一次报满」。
2. **缩短间隔直接线性变快**：每拍计 60s，间隔 5s 就是 12×，间隔 1.2s 就是 50×（实测 25.6×）。
3. **服务端有约 30s 的落库延迟**：`cards.playTime` 不是逐拍同步，而是每 ~30s 采一次样
   （`#6 wall=30s server=240`、`#12 wall=63s server=660`）。因此单任务点的**下限约 30–40s**，
   再快也要等一次采样。
4. **真正的 QPS 天花板是本地限速器**：`cxrush/session.py::_pace()` 用一把全局锁串行化所有请求，
   `DEFAULT_MIN_INTERVAL`（`CXRUSH_MIN_INTERVAL`，默认 0.4s）决定总 QPS。
   并行 watcher 的吞吐 ≈ `1/min_interval`，不是 worker 数。
5. 判定只看 `cards.isPassed`；心跳响应里的 `isPassed` 恒为 false（报 true 也是假的，
   实测 1216691911/1216691912/1216691917/1216691924 全部 `beat=true` 但 `cards=false`）。
6. `job=true` ≠ 完成，`job` 只表示「任务点已下发/待完成」，只有 `isPassed=true` 才算。

所以正确的加速模型是：**每拍 60s + 极短间隔（1.5s 左右）+ 多任务点并行**，
总墙钟 ≈ `Σduration / 60 × interval / workers`，而不是「靠拍数堆」或「一次报满」。

## 待校准清单

| 材料 | 状态 |
|---|---|
| 视频心跳 `enc` | ✅ 已破解，见上 |
| `otherInfo` 截断规则 | ✅ 已确认（`&courseId=` 是独立参数） |
| 心跳 Referer | ✅ 必须是 cards URL |
| 测验 hex→数值 id 跳转 | ✅ 已打通（api/work → workHandle/handle） |
| 交卷两段式 + `answerwqbid` | ✅ 已打通（实拿 100 分） |
| 字体混淆 | ✅ 95% 还原 |
| 文档任务点上报 | ⚠️ 待做 |
| 无 `jobid` 附件用 `jobid=<aid>` | ✅ 已确认（否则永不判完成） |
| 音频任务点 `dtype=Audio` | ✅ 已确认（否则永不判完成） |
| 弹题 | ✅ 协议直刷天然规避 |

`cxrush doctor` 会告诉你还差哪几个。
