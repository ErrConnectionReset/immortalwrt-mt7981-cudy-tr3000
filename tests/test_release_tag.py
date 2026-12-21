import os
import subprocess
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / ".github/release-tag.sh"


@unittest.skipUnless(os.name == "posix", "Linux runner integration test")
class ReleaseTagTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = dict(os.environ, GITHUB_REPOSITORY="test/firmware", TZ="Asia/Shanghai",
                        PATH=f"{self.root}:/usr/bin:/bin", GIT_ALLOW_PROTOCOL="file")
        gh = self.root / "gh"
        gh.write_text("""#!/bin/bash
case "$*" in
    *actions/runs/*) echo 2026-12-21T04:19:00Z ;;
    *--paginate*releases*) echo "$RELEASES" ;;
    *) exit 1 ;;
esac
""")
        gh.chmod(0o755)
        self.git("init", "-q", "-b", "main")
        self.git("init", "--bare", "-q", "remote.git")
        self.git("remote", "add", "origin", str(self.root / "remote.git"))
        self.sha = self.revision()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, env=self.env, text=True).strip()

    def revision(self):
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.org",
                 "commit", "--allow-empty", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def invoke(self, action, run="10", sha=None, releases="", fail=False):
        out = self.root / "out"
        out.write_text("")
        env = dict(self.env, GITHUB_OUTPUT=str(out), GITHUB_RUN_ID=run, RELEASES=releases,
                   BUILD_REPO_SHA=sha or self.sha, RELEASE_TAG=f"ImmortalWrt-20261221-121900-{run}")
        result = subprocess.run(["bash", SCRIPT, action], cwd=self.root, env=env,
                                text=True, capture_output=True)
        self.assertEqual(result.returncode != 0, fail, result.stdout + result.stderr)
        return out.read_text()

    def test_concurrent_tags_and_rerun_after_main_changes(self):
        self.assertIn("created=true", self.invoke("reserve"))
        self.assertIn("created=true", self.invoke("reserve", run="11"))
        later = self.revision()
        self.assertNotIn("created=true", self.invoke("reserve"))
        self.invoke("verify")
        self.invoke("reserve", sha=later, fail=True)
        self.invoke("cleanup")
        self.invoke("verify", fail=True)
        self.invoke("verify", run="11")
        self.assertIn("created=true", self.invoke("reserve"))

    def test_cleanup_protects_release_and_moved_tag(self):
        self.invoke("reserve")
        tag = "ImmortalWrt-20261221-121900-10"
        self.invoke("cleanup", releases="other\n" + tag)
        self.invoke("verify")
        (self.root / "gh").write_text("#!/bin/bash\nexit 1\n")
        self.invoke("cleanup")
        self.invoke("verify")
        (self.root / "gh").write_text("#!/bin/bash\nexit 0\n")
        later = self.revision()
        self.git("--git-dir=remote.git", "fetch", "-q", str(self.root), "main")
        self.git("--git-dir=remote.git", "update-ref", "refs/tags/" + tag, later)
        self.invoke("cleanup", fail=True)
        self.invoke("verify", sha=later)
