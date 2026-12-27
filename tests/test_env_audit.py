"""Tests for EnvAudit static Python dependency auditor."""
import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "env-audit" / "scripts" / "env_audit.py"
spec = importlib.util.spec_from_file_location("env_audit", SCRIPT)
ea = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ea)


def run(args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = ea.main(args)
    return code, out.getvalue(), err.getvalue()


def write(root, rel, content):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


class EnvAuditTests(unittest.TestCase):
    def test_clean_pinned_project_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "app.py", "import json\nimport numpy as np\nimport yaml\nimport helper\n")
            write(root, "helper.py", "X = 1\n")
            write(root, "requirements.txt", "numpy==1.26.4\nPyYAML==6.0.2\n")
            write(root, ".python-version", "3.10.12\n")
            out = root / "out"
            code, stdout, _ = run(["audit", str(root), "--out", str(out)])
            self.assertEqual(code, 0, stdout)
            for name in ("deps_matrix.csv", "report.json", "report.html"):
                self.assertTrue((out / name).exists(), name)

    def test_undeclared_import_and_alias_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "main.py", "import cv2\nimport einops\n")
            write(root, "requirements.txt", "opencv-python-headless==4.9.0.80\n")
            write(root, ".python-version", "3.10\n")
            report = ea.audit_repo(root)
            undecl = [i for i in report["issues"] if i["code"] == "UNDECLARED_IMPORT"]
            self.assertEqual(len(undecl), 1)
            self.assertIn("einops", undecl[0]["message"])

    def test_version_conflict_across_manifests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "main.py", "import numpy\n")
            write(root, "requirements.txt", "numpy==1.26.4\n")
            write(root, "environment.yml", "name: x\ndependencies:\n  - python=3.10\n  - numpy=2.0.1\n")
            report = ea.audit_repo(root)
            self.assertIn("VERSION_CONFLICT", [i["code"] for i in report["issues"]])

    def test_local_file_and_unpinned_vcs_dep(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "main.py", "import os\n")
            write(root, "requirements.txt", (
                "foo @ file:///home/alice/wheels/foo.whl\n"
                "git+https://github.com/org/repo.git@main\n"
                "git+https://github.com/org/pinned.git@v1.2.0\n"
            ))
            write(root, ".python-version", "3.10\n")
            report = ea.audit_repo(root)
            codes = [i["code"] for i in report["issues"]]
            self.assertIn("LOCAL_FILE_DEP", codes)
            self.assertEqual(codes.count("UNPINNED_VCS_DEP"), 1)

    def test_platform_specific_dep_with_and_without_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "main.py", "import os\n")
            write(root, "requirements.txt", (
                "pywin32==306\n"
                'uvloop==0.19.0; sys_platform != "win32"\n'
            ))
            write(root, ".python-version", "3.10\n")
            report = ea.audit_repo(root)
            plat = [i for i in report["issues"] if i["code"] == "PLATFORM_SPECIFIC_DEP"]
            self.assertEqual(len(plat), 1)
            self.assertIn("pywin32", plat[0]["message"])

    def test_pyproject_parsing_and_python_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "main.py", "import requests\n")
            write(root, "pyproject.toml", (
                '[project]\nname = "demo"\nrequires-python = ">=3.9"\n'
                'dependencies = [\n  "requests==2.32.3",\n]\n'
            ))
            report = ea.audit_repo(root)
            self.assertEqual(report["summary"]["errors"], 0)
            self.assertEqual(report["summary"]["warnings"], 0)
            self.assertTrue(report["summary"]["python_versions"])

    def test_duplicate_and_unpinned_warnings_exit_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "main.py", "import numpy\n")
            write(root, "requirements.txt", "numpy>=1.26\nnumpy>=1.26\n")
            write(root, ".python-version", "3.10\n")
            code, stdout, _ = run(["audit", str(root), "--out", str(root / "out")])
            self.assertEqual(code, 1, stdout)
            report = json.loads((root / "out" / "report.json").read_text(encoding="utf-8"))
            codes = {i["code"] for i in report["issues"]}
            self.assertIn("UNPINNED_DEPENDENCY", codes)
            self.assertIn("DUPLICATE_DEPENDENCY", codes)

    def test_no_manifest_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "main.py", "import numpy\n")
            report = ea.audit_repo(root)
            codes = {i["code"] for i in report["issues"]}
            self.assertIn("NO_DEPENDENCY_MANIFEST", codes)
            self.assertIn("UNDECLARED_IMPORT", codes)

    def test_unused_dependency_is_info_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "main.py", "import json\n")
            write(root, "requirements.txt", "pytest==8.2.0\n")
            write(root, ".python-version", "3.10\n")
            code, stdout, _ = run(["audit", str(root), "--out", str(root / "out")])
            self.assertEqual(code, 0, stdout)
            report = json.loads((root / "out" / "report.json").read_text(encoding="utf-8"))
            self.assertEqual([i["code"] for i in report["issues"]], ["UNUSED_DEPENDENCY"])

    def test_dockerfile_python_version_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "main.py", "import json\n")
            write(root, "requirements.txt", "numpy==1.26.4\n")
            write(root, "Dockerfile", "FROM python:3.11-slim\nWORKDIR /app\n")
            report = ea.audit_repo(root)
            self.assertNotIn("MISSING_PYTHON_VERSION", [i["code"] for i in report["issues"]])

    def test_html_escaping_and_csv_matrix(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "main.py", "import os\n")
            write(root, "requirements.txt", "bad @ file:///home/<script>alert(1)</script>/x.whl\n")
            report = ea.audit_repo(root)
            html = ea.render_html(report)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
            self.assertNotIn("<script>alert(1)</script>", html)
            csv_text = ea.render_matrix_csv(report)
            self.assertIn("package,source,line", csv_text)

    def test_invalid_inputs_return_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(run(["audit", str(root / "nope")])[0], 2)
            empty_dir = root / "empty"
            empty_dir.mkdir()
            self.assertEqual(run(["audit", str(empty_dir)])[0], 2)

    def test_demo_reproduces_expected_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            code, stdout, _ = run(["audit", str(ROOT / "demo" / "project"), "--out", str(out)])
            self.assertEqual(code, 2, stdout)
            report = json.loads((out / "report.json").read_text(encoding="utf-8"))
            codes = {i["code"] for i in report["issues"]}
            for expected in ("UNDECLARED_IMPORT", "VERSION_CONFLICT", "LOCAL_FILE_DEP",
                             "UNPINNED_DEPENDENCY", "UNPINNED_VCS_DEP", "PLATFORM_SPECIFIC_DEP",
                             "DUPLICATE_DEPENDENCY", "MISSING_PYTHON_VERSION", "UNUSED_DEPENDENCY"):
                self.assertIn(expected, codes)


if __name__ == "__main__":
    unittest.main()
