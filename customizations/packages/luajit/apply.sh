#!/bin/bash
# LuaJIT 有两个提供者。旧版元数据生成器会将选择条件传给架构限制，
# 形成 depends on !(PACKAGE_luajit2<PACKAGE_自身) || !riscv64。
# 只修正这五个消费者的这条限制，保留 select 的原始优先级和 LuaJIT 的架构检查。
file=scripts/package-metadata.pl
[[ -f "$file" ]] || exit 0
python3 - "$file" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
text = path.read_text()
anchor = 'my $condition = $parent_condition;'
fix = '''if ($only_dep && $depend eq '!riscv64'
            && $pkgname =~ /^(?:dnsdist(?:-full)?|snort3|openappid|knot-resolver)$/
            && $condition eq "PACKAGE_luajit2<PACKAGE_$pkgname") {
            $condition = "!PACKAGE_luajit2";
        }'''
if text.count(anchor) == 1 and fix not in text and 'PACKAGE_${vdeps[0]}<PACKAGE_$pkgname' in text:
    path.write_text(text.replace(anchor, anchor + '\n\t\t' + fix))
    print("Applied LuaJIT provider dependency compatibility fix")
PY
