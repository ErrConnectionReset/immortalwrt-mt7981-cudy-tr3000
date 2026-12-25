import os
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


metrics = runpy.run_path(str(Path(__file__).resolve().parents[1] / ".github/build-metrics.py"))
runner = runpy.run_path(str(Path(__file__).resolve().parents[1] / ".github/runner-info.py"))


class BuildMetricsTests(unittest.TestCase):
    def test_packages(self):
        with tempfile.TemporaryDirectory() as temp:
            log = Path(temp) / "times.tsv"
            self.assertIn("无可用", metrics["packages"](log))
            self.assertIn("阶段已从缓存恢复", metrics["packages"](log, tools_restored=True))
            log.write_text("package/a/compile\t5.00\t8.00\t0\ninvalid\n"
                           "package/b/host-compile\t120.00\t204.00\t1\n")
            report = metrics["packages"](log)
            self.assertLess(report.index("host-compile"), report.index("a/compile"))
            self.assertIn("00:02:00 | 204.0 | 1", report)

    def test_runner_metrics(self):
        speed = runner["memory_speed"]
        with patch.dict(speed.__globals__, command=lambda *args: "Speed: Unknown"):
            self.assertIn("未提供", speed())
        with patch.dict(speed.__globals__, command=lambda *args: "Configured Memory Speed: 3200 MT/s"):
            self.assertEqual(speed(), "3200 MT/s")
        rate = runner["throughput"]
        with patch.dict(os.environ, RUNNER_TEMP="."), patch.dict(
                rate.__globals__, received=lambda p: 10000000 if p.name == "dev" else 0):
            self.assertEqual(rate(2), "40.0 Mbit/s")
            self.assertEqual(rate(0), "不可用")

    def test_shared_build_directory(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(temp.name)
        for name, timestamp in [
            ("host/stamp/.tools_compile_111", 50),
            ("toolchain-a/stamp/.toolchain_compile", 120),
            ("target-a/stamp/.package_compile", 210),
        ]:
            path = Path("staging_dir") / name
            path.parent.mkdir(parents=True)
            path.touch()
            os.utime(path, (timestamp, timestamp))
        report = metrics["stages"](100, 220)
        self.assertNotIn("主机工具", report)
        self.assertIn("工具链 +00:00:20", report)
        self.assertIn("软件包编译 +00:01:30", report)
        self.assertIn("未检测到", metrics["stages"](230, 240))

    def test_ccache_delta(self):
        before = dict(direct_cache_hit=100, preprocessed_cache_hit=10,
                      cache_miss=50, cleanups_performed=1)
        after = dict(before, direct_cache_hit=51700, preprocessed_cache_hit=24, cache_miss=224)
        self.assertIn("51614/51788（99.66%）", metrics["usage"](before, after))
        self.assertIn("无可缓存调用", metrics["usage"](after, after))
