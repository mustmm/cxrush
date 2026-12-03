"""极简 .env 加载：不引入依赖，只在启动时把 KEY=VALUE 灌进 os.environ。

查找顺序（都不覆盖已存在的环境变量）：
1. 当前目录 .env
2. 包所在项目根 .env
3. CXRUSH_HOME/.env
"""
from __future__ import annotations

import os
from pathlib import Path

_FILES = (
    Path.cwd() / ".env",
    Path(__file__).resolve().parent.parent / ".env",
)


def _candidates() -> list[Path]:
    files = list(_FILES)
    home = os.getenv("CXRUSH_HOME", "").strip()
    if home:
        files.append(Path(home) / ".env")
    files.append(Path.home() / ".cxrush" / ".env")
    return files


def load_env() -> list[str]:
    """把找到的 .env 读进环境变量，返回读取过的文件列表。"""
    loaded: list[str] = []
    for path in _candidates():
        try:
            if not path.is_file():
                continue
            for raw in path.read_text("utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                if key.startswith("export "):
                    key = key[7:].strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
            loaded.append(str(path))
        except OSError:
            continue
    return loaded
