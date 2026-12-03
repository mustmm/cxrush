"""协议常量集中地。

所有随超星客户端版本变化的量（密钥 / 盐 / 字段顺序 / UA）只允许出现在本文件，
升级时改这里 + 重新抓包即可，别散落到业务代码里。

标了 CALIBRATE 的值是算法占位，运行时由 crypto.require() 检查，
探测到未校准会直接抛错，而不是让你带着一个必然失败的请求去打服务器。
"""
from __future__ import annotations

import os

HOST = {
    "mooc1": "https://mooc1.chaoxing.com",
    "mooc2": "https://mooc2-ans.chaoxing.com",
    "passport": "https://passport2.chaoxing.com",
    "passport1": "https://passport.chaoxing.com",
    "pan": "https://pan-yz.chaoxing.com",
}

UA_DESKTOP = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

# 网页端课程页的 Referer 必须带课程上下文，否则 ananas/status 会 403
REFERER_CHAPTER = (
    "https://mooc1.chaoxing.com/mycourse/studentstudy"
    "?chapterId={chapter_id}&courseId={course_id}&clazzid={class_id}&enc=check&openc=source"
)

# ---- CALIBRATE：协议签名族 ------------------------------------------------
# 三套签名在客户端里是并存的，别混用：
#   enc      : 作业 / 测验提交页面的 getEnc()，md5(明文 + 盐)
#   cxsign   : App 端 header 签名，参数按 key 升序拼 "kv" 后加 per-install secret
#   otherInfo: 视频心跳里的 JSON 载荷，AES/CBC 后 base64
# 下面三组值必须用真机抓包回填，或用环境变量覆盖（见 cxrush/crypto.py）。
CALIB = {
    "WORK_ENC_SALT": os.getenv("CXRUSH_WORK_ENC_SALT", "CALIBRATE"),
    "CXSIGN_SECRET": os.getenv("CXRUSH_CXSIGN_SECRET", "CALIBRATE"),
    "OTHERINFO_KEY": os.getenv("CXRUSH_OTHERINFO_KEY", "CALIBRATE"),
    "OTHERINFO_IV": os.getenv("CXRUSH_OTHERINFO_IV", "CALIBRATE"),
    "OTHERINFO_TEMPLATE": {
        # 真机抓包后把字段名照抄进来（键名是混淆过的短名，不能猜）
        "ts": 0,
        "rt": 0,
        "vt": 0,
        "bt": 0,
    },
}

# ---- 视频心跳 enc（2026-12 实测已逆出，三条真实样本全命中）----------------
# 播放器源码：Ext.String.format(TEMPLATE, clazzId, userid, jobid, objectId,
#                              playingTime*1000, SALT, duration*1000, clipTime)
# 然后 md5(该字符串)。样例：
#   [<clazzid>][<uid>][<jobid>][<objectid>][<playingTime*1000>][<salt>][<duration*1000>][<clipTime>]
#   → bc32ff9a53331f7649f28c1d868eaf7d
VIDEO_ENC_SALT = os.getenv("CXRUSH_VIDEO_ENC_SALT", "d_yHJ!$pdA~5")
VIDEO_ENC_TEMPLATE = "[{0}][{1}][{2}][{3}][{4}][{5}][{6}][{7}]"

# 心跳上报的服务端去重窗口：同一任务点 60s 内的重复提交不计时长
BEAT_MIN_WALL_INTERVAL = 60.0

# 视频任务点的通过线：观看时长需 ≥ 总时长 * 该比例
PASS_RATIO = 0.90

# 章节测验的"高分"阈值：交卷回读分数 ≥ 它才把答案写进题库复用
PASS_SCORE = float(os.getenv("CXRUSH_PASS_SCORE", "90"))

# 单次上报允许的最大进度跃迁（seconds of clipTime），超过容易被判异常
MAX_CLIP_JUMP = 300.0

DEFAULT_TIMEOUT = 20.0
# 请求间最小间隔（秒）。并行 watcher 共用一把限速锁，所以这个值决定总 QPS：
# 1.2 → 0.83 req/s（保守）；实测 0.4 仍稳定可用。
DEFAULT_MIN_INTERVAL = float(os.getenv("CXRUSH_MIN_INTERVAL", "0.4"))
