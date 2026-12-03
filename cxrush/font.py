"""超星（学习通）字体混淆解码。

作业/测验页面把正文字符替换成一批生僻汉字（如 "李泽厚" 写成 "李岈厚"），
再用内嵌的 `font-cxsecret` 字体把这批码位画回正确的字形。
所以要还原文本，必须做「字形匹配」：

1. 从 HTML 里抽出 base64 TTF；
2. 用这个字体渲染每个被混淆的码位 → 得到真实字形位图；
3. 用系统字体（宋体/雅黑/黑体）渲染常用汉字候选 → 位图；
4. 位图取最近邻。

结果按字体哈希缓存到状态目录，同一套字体不用重复算。
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
from pathlib import Path

FONT_RE = re.compile(
    r"font-cxsecret'?;\s*src:\s*url\('?data:application/font-(?:ttf|woff2?);charset=utf-8;base64,([A-Za-z0-9+/=]+)"
)

# 参考字体：优先宋体（超星的字形接近印刷宋体），再雅黑/黑体投票
REF_FONTS = [
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\Deng.ttf",
]

GRID = 24          # 归一化位图边长
INK_THRESHOLD = 0.10  # 墨点太少视为空白字形


def extract_font(html: str) -> bytes | None:
    """从页面 HTML 里抽出内嵌的混淆字体。"""
    m = FONT_RE.search(html)
    if not m:
        return None
    try:
        return base64.b64decode(m.group(1))
    except Exception:
        return None


def _candidates() -> list[str]:
    """候选字集：GB2312 一二级汉字 + 常用符号 + 数字字母。"""
    chars = set()
    for b1 in range(0xB0, 0xF8):
        for b2 in range(0xA1, 0xFF):
            try:
                chars.add(bytes([b1, b2]).decode("gb2312"))
            except UnicodeDecodeError:
                continue
    extra = "，。？！、；：“”‘’（）《》〈〉—…·【】％＃＠＆＊＋－／：；＜＞＝"
    chars.update(extra)
    chars.update("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")
    return sorted(chars)


def _render(text: str, font_path: str, size: int = 56, index: int = 0):
    """把单个字符渲染成归一化位图（numpy float32, GRID*GRID），返回 None 表示空白。"""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    try:
        font = ImageFont.truetype(font_path, size, index=index)
    except Exception:
        return None
    canvas = Image.new("L", (size * 2, size * 2), 0)
    draw = ImageDraw.Draw(canvas)
    try:
        draw.text((size // 2, size // 2), text, font=font, fill=255)
    except Exception:
        return None
    bbox = canvas.getbbox()
    if not bbox:
        return None
    crop = canvas.crop(bbox).resize((GRID, GRID), Image.BILINEAR)
    arr = np.asarray(crop, dtype=np.float32) / 255.0
    if arr.mean() < INK_THRESHOLD:
        return None
    return arr


def _render_font_bytes(ttf: bytes, size: int = 56):
    """把内嵌字体写到临时文件后用 PIL 渲染（PIL 不能直接吃 BytesIO 的 ttc）。"""
    import tempfile

    tmp = tempfile.NamedTemporaryFile(suffix=".ttf", delete=False)
    tmp.write(ttf)
    tmp.close()
    return tmp.name


def _render_codepoints(ttf_path: str, codepoints: list[int]):
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    out = {}
    size = 56
    try:
        font = ImageFont.truetype(ttf_path, size)
    except Exception:
        return out
    for cp in codepoints:
        canvas = Image.new("L", (size * 2, size * 2), 0)
        draw = ImageDraw.Draw(canvas)
        try:
            draw.text((size // 2, size // 2), chr(cp), font=font, fill=255)
        except Exception:
            continue
        bbox = canvas.getbbox()
        if not bbox:
            continue
        crop = canvas.crop(bbox).resize((GRID, GRID), Image.BILINEAR)
        arr = np.asarray(crop, dtype=np.float32) / 255.0
        if arr.mean() < INK_THRESHOLD:
            continue
        out[cp] = arr
    return out


def build_map(ttf: bytes, ref_fonts: list[str] | None = None) -> dict[str, str]:
    """混淆码位 → 真实字符。"""
    import numpy as np
    from fontTools.ttLib import TTFont

    try:
        font = TTFont(io.BytesIO(ttf))
        codepoints = sorted(font.getBestCmap().keys())
    except Exception:
        return {}
    if not codepoints:
        return {}

    tmp_path = _render_font_bytes(ttf)
    try:
        targets = _render_codepoints(tmp_path, codepoints)
    finally:
        try:
            Path(tmp_path).unlink()
        except OSError:
            pass

    cands = _candidates()
    names = ref_fonts or [p for p in REF_FONTS if Path(p).exists()]
    if not names:
        return {}

    # 每个参考字体各算一套候选特征，逐字形取「该字体下的最近邻」，多字体投票
    votes: dict[int, dict[str, float]] = {cp: {} for cp in targets}
    for font_path in names:
        feats, chars = [], []
        for ch in cands:
            arr = _render(ch, font_path)
            if arr is None:
                continue
            feats.append(arr.ravel())
            chars.append(ch)
        if not feats:
            continue
        mat = np.stack(feats)                      # (N, GRID*GRID)
        mat = mat / (np.linalg.norm(mat, axis=1, keepdims=True) + 1e-6)
        for cp, arr in targets.items():
            v = arr.ravel()
            v = v / (np.linalg.norm(v) + 1e-6)
            sims = mat @ v                          # 余弦相似度
            top = np.argsort(-sims)[:3]
            for rank, idx in enumerate(top):
                score = float(sims[idx]) / (1.0 + 0.05 * rank)
                ch = chars[idx]
                votes[cp][ch] = votes[cp].get(ch, 0.0) + score

    return {chr(cp): max(v.items(), key=lambda kv: kv[1])[0] for cp, v in votes.items() if v}


def load_map(html: str, home: Path) -> dict[str, str]:
    """带缓存：同一套字体只解一次。"""
    ttf = extract_font(html)
    if not ttf:
        return {}
    digest = hashlib.sha1(ttf).hexdigest()[:16]
    cache = Path(home) / f"fontmap_{digest}.json"
    if cache.exists():
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except Exception:
            pass
    mapping = build_map(ttf)
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(mapping, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return mapping


def decode(text: str, mapping: dict[str, str]) -> str:
    """按映射表把混淆文本还原。未收录的字符原样保留。"""
    if not mapping:
        return text
    return "".join(mapping.get(ch, ch) for ch in text)
