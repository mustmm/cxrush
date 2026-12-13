"""知到 / 智慧树（zhihuishu）支持。

与学习通（cxrush 原有能力）并列的第二条协议线：

* 账号体系不同 —— 只用 ``jt-cas`` 等 Cookie，不做密码登录；
* 加解密不同 —— 所有请求体都是 ``secretStr=<AES-CBC-PKCS7(base64)>``；
* 上报结构不同 —— ``saveDatabaseIntervalTimeV2`` 的四个字段是混淆过的
  ``ewssw / sdsew / zwsds / courseId``，没有可读字段名。

入口：``cxrush zhs ...``（见 ``cxrush.cli``）。
"""

from .crypto import decrypt, playing_encrypt, secret, watch_point
from .engine import ZHS_PLATFORM_NAME, WatchOutcome, watch_course, watch_lesson
from .models import ZhsCourse, ZhsLesson, ZhsQuizPoint
from .session import ZhsSession

__all__ = [
    "ZHS_PLATFORM_NAME",
    "ZhsCourse",
    "ZhsLesson",
    "ZhsQuizPoint",
    "ZhsSession",
    "WatchOutcome",
    "decrypt",
    "playing_encrypt",
    "secret",
    "watch_course",
    "watch_lesson",
    "watch_point",
]
