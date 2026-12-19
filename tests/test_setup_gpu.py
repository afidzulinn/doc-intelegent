"""Exercise the native installer with an inert Docker stand-in. No driver or daemon required."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from deploy import verify_gpu


ROOT = Path(__file__).resolve().parents[1]
STUB = """\
import json, os, sys
args = sys.argv[1:]
with open('commands', 'a', encoding='utf-8') as stream:
    print(json.dumps(args), file=stream)
if os.environ.get('FAIL_STEP') in args:
    sys.exit(1)
if 'exec' in args:
    assert 'def check_worker()' in sys.stdin.read()
"""


class SetupGpuTest(unittest.TestCase):
    def run_installer(self, *flags, fail=None, expected=True):
        ext = ".cmd" if os.name == "nt" else ".sh"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "deploy").mkdir()
            (path / "deploy/verify_gpu.py").write_bytes((ROOT / "deploy/verify_gpu.py").read_bytes())
            (path / "standin.py").write_text(STUB, encoding="utf-8")
            for launcher in ("setup-gpu", "start"):
                name = launcher + ext
                body = (ROOT / name).read_text(encoding="utf-8")
                body = body.replace("docker compose", f'"{sys.executable}" standin.py compose')
                self.assertNotIn("docker ", body)
                (path / name).write_text(body, encoding="utf-8")
            command = (["cmd.exe", "/d", "/c", "setup-gpu.cmd"] if os.name == "nt"
                       else ["sh", "./setup-gpu.sh"])
            run = subprocess.run([*command, *flags], cwd=tmp, timeout=90, text=True,
                                 capture_output=True, env={**os.environ, "FAIL_STEP": fail or "none",
                                                           "DOCINTEL_QWEN": "0"})
            self.assertEqual(run.returncode == 0, expected, run.stdout + run.stderr)
            return [json.loads(line) for line in (path / "commands").read_text().splitlines()]

    def test_install_provisions_and_requires_both_services(self):
        calls = self.run_installer()
        self.assertEqual([c[-1] for c in calls if "build" in c], ["api", "worker"])
        self.assertEqual([c[-1] for c in calls if "run" in c][:3], ["gpu-check", "models", "qwen-models"])
        self.assertEqual([c[-1] for c in calls if "up" in c], ["qwen", "worker"])
        self.assertEqual([c[-1] for c in calls if "exec" in c], ["api", "worker"])

    def test_offline_never_pulls_or_builds(self):
        calls = self.run_installer("--offline")
        self.assertTrue(any(c[-1] == "verify-models" for c in calls))
        for c in calls:
            self.assertFalse({"pull", "build", "--build", "models", "qwen-models"} & set(c))
            if "run" in c or "up" in c:
                self.assertEqual(c[c.index("--pull") + 1], "never")
        self.assertIn("compose.gpu.yaml", next(c for c in calls if "up" in c and c[-1] == "worker"))

    def test_no_deployment_if_preparation_failed(self):
        for flags, step in [((), "gpu-check"), ((), "qwen-models"), (("--offline",), "verify-models")]:
            with self.subTest(step=step):
                calls = self.run_installer(*flags, fail=step, expected=False)
                self.assertFalse(any("up" in c for c in calls))

    def test_check_does_not_deploy(self):
        calls = self.run_installer("--check")
        self.assertTrue(all({"config", "exec", "port"} & set(c) for c in calls))
        self.assertEqual([c[-1] for c in calls if "exec" in c], ["api", "worker"])
        calls = self.run_installer("--check", fail="exec", expected=False)
        self.assertEqual(calls[-1][-1], "api")


class VerifyGpuTest(unittest.TestCase):
    def test_worker_must_be_ready_on_gpu(self):
        ready = dict(status="ok", worker_status="ready", device="gpu", ocr_files="present",
                     backend="onnxruntime", fallback_reason=None)
        for change in ({}, {"device": "cpu"}, {"worker_status": "unavailable"},
                       {"fallback_reason": "gpu_start_failed"}, {"ocr_files": "missing"}):
            with patch.object(verify_gpu, "local_json", side_effect=[{"offline_mode": True}, ready | change]):
                if change:
                    with self.assertRaises(SystemExit):
                        verify_gpu.check_api()
                else:
                    verify_gpu.check_api()

    def test_qwen_must_match(self):
        with patch.dict(os.environ, OCR_DEVICE="gpu", QWEN_VL_ENABLED="true"):
            with patch.object(verify_gpu, "local_json", return_value={"data": [{"id": "Qwen3-VL-4B-Instruct"}]}):
                verify_gpu.main("worker")
            for models in ([], [{"id": "other"}]):
                with patch.object(verify_gpu, "local_json", return_value={"data": models}), self.assertRaises(SystemExit):
                    verify_gpu.main("worker")
        with patch.dict(os.environ, QWEN_VL_ENABLED="false"), self.assertRaises(SystemExit):
            verify_gpu.main("worker")


if __name__ == "__main__":
    unittest.main()
