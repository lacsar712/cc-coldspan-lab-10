#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""race_cs_10 根入口：实际脚本在 scripts/race_cs_10.py。

方便按任务卡以 `python race_cs_10.py` 或 `./race_cs_10.py` 调用。
"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parent / "scripts" / "race_cs_10.py"

if __name__ == "__main__":
    sys.argv[0] = str(TARGET)
    runpy.run_path(str(TARGET), run_name="__main__")
