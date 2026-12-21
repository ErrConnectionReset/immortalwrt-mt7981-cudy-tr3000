#!/bin/bash
# 三种 TR3000 共用此设备树。仅解除 FIP 的只读标记，不自动加载全局解锁模块。
# 写错引导固件可能导致设备无法启动。上游变更分区布局时停止构建，先人工核对。
set -e
dtsi=target/linux/mediatek/dts/mt7981b-cudy-tr3000-v1.dtsi
python3 - "$dtsi" <<'PY'
from pathlib import Path
import re
import sys

path = Path(sys.argv[1])
source = path.read_text()
node = re.compile(
    r'(?m)(^[ \t]*partition@3c0000\s*\{\s*label\s*=\s*"FIP";\s*'
    r'reg\s*=\s*<0x3c0000\s+0x0200000>;[ \t]*\n)'
    r'([ \t]*read-only;[ \t]*\n)?(?=[ \t]*\};)'
)
updated, count = node.subn(r'\1', source)
if count != 1 or source.count('"FIP"') != 1:
    sys.exit(f"Unexpected TR3000 FIP layout in {path}")
if updated != source:
    path.write_text(updated)
print("TR3000 FIP: read-only flag cleared")
PY
