import os
import runpy
import tempfile
import unittest
from pathlib import Path


metrics = runpy.run_path(str(Path(__file__).resolve().parents[1] / ".github/build-metrics.py"))


class BuildMetricsTests(unittest.TestCase):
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
