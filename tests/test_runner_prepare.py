import os
from collections import namedtuple
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
disk = runpy.run_path(str(ROOT / ".github/disk-metrics.py"))


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "Linux runner tests")
class RunnerPreparationTests(unittest.TestCase):
    def test_only_missing_packages_are_installed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            # 模拟 dpkg、sudo 和 APT，测试中不修改实际系统依赖或目录。
            query = root / "dpkg-query"
            query.write_text('#!/bin/bash\ncase "$3" in present) printf installed;; broken) printf unpacked;; *) exit 1;; esac\n')
            sudo = root / "sudo"
            sudo.write_text('#!/bin/bash\nprintf "%s\n" "$*" >> "$CALLS"\n')
            query.chmod(0o755)
            sudo.chmod(0o755)
            env = dict(os.environ, PATH=str(root) + ":" + os.environ["PATH"],
                       CALLS=str(root / "calls"), GITHUB_STEP_SUMMARY=str(root / "summary"),
                       TZ="Asia/Shanghai", USER="runner")
            for packages, expected in [
                (["present"], []),
                (["present", "broken", "absent"], [
                    "-E apt-get -qq update", "-E apt-get -qq install -y broken absent"]),
            ]:
                (root / "calls").write_text("")
                subprocess.run(["bash", str(ROOT / ".github/runner-prepare.sh"), *packages],
                               env=env, check=True, capture_output=True, text=True)
                calls = (root / "calls").read_text().splitlines()
                self.assertEqual([line for line in calls if "apt-get" in line], expected)

    def test_disk_report_across_devices(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log = root / "disk.tsv"
            with patch.dict(os.environ, GITHUB_STEP_SUMMARY=str(root / "summary")):
                usage = namedtuple("Usage", "total used free")
                for phase, free in [("准备", 80), ("256M", 75), ("256M", 43),
                                    ("128M", 50), ("128M", 38), ("固件收集", 40)]:
                    with patch("shutil.disk_usage", return_value=usage(100 * 2**30, (100 - free) * 2**30, free * 2**30)):
                        disk["sample"](log, phase)
                disk["report"](log)
            report = (root / "summary").read_text()
            self.assertIn("| 256M | 75.00 | 43.00 | 43.00 | 2 |", report)
            self.assertIn("| 128M | 50.00 | 38.00 | 38.00 | 2 |", report)
            self.assertIn("| 全轮 | 80.00 | 38.00 | 40.00 | 6 |", report)
