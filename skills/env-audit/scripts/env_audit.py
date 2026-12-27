"""EnvAudit | static dependency, lockfile, and reproducibility auditor for research Python repos.

Offline, Python 3.9+ standard library only. Never executes target code.
Parses requirements*.txt, pyproject.toml, environment.yml/yaml, .python-version,
Dockerfile, and Python AST imports to flag undeclared imports, cross-file version
conflicts, local file dependencies, unpinned VCS/package versions, platform-locked
packages without environment markers, duplicates, missing Python version declarations,
and unused dependencies. Writes deps_matrix.csv, report.json, and report.html.
"""
import argparse
import ast
import csv
import io
import json
import re
import sys
from html import escape
from pathlib import Path

SEV_ORDER = {"ERROR": 0, "WARN": 1, "INFO": 2}
SKIP_DIRS = {
    ".git", "__pycache__", ".venv", "venv", "env", "node_modules",
    ".pytest_cache", ".mypy_cache", "build", "dist", "preview", "out",
}
STDLIB_BASE = {
    "abc", "aifc", "argparse", "array", "ast", "asynchat", "asyncio", "asyncore",
    "atexit", "audioop", "base64", "bdb", "binascii", "binhex", "bisect", "builtins",
    "bz2", "calendar", "cgi", "cgitb", "chunk", "cmath", "cmd", "code", "codecs",
    "codeop", "collections", "colorsys", "compileall", "concurrent", "configparser",
    "contextlib", "contextvars", "copy", "copyreg", "cProfile", "crypt", "csv",
    "ctypes", "curses", "dataclasses", "datetime", "dbm", "decimal", "difflib",
    "dis", "distutils", "doctest", "email", "encodings", "ensurepip", "enum",
    "errno", "faulthandler", "fcntl", "filecmp", "fileinput", "fnmatch", "fractions",
    "ftplib", "functools", "gc", "getopt", "getpass", "gettext", "glob", "graphlib",
    "grp", "gzip", "hashlib", "heapq", "hmac", "html", "http", "idlelib", "imaplib",
    "imghdr", "imp", "importlib", "inspect", "io", "ipaddress", "itertools", "json",
    "keyword", "lib2to3", "linecache", "locale", "logging", "lzma", "mailbox",
    "mailcap", "marshal", "math", "mimetypes", "mmap", "modulefinder", "msilib",
    "msvcrt", "multiprocessing", "netrc", "nis", "nntplib", "numbers", "operator",
    "optparse", "os", "ossaudiodev", "pathlib", "pdb", "pickle", "pickletools",
    "pipes", "pkgutil", "platform", "plistlib", "poplib", "posix", "posixpath",
    "pprint", "profile", "pstats", "pty", "pwd", "py_compile", "pyclbr", "pydoc",
    "queue", "quopri", "random", "re", "readline", "reprlib", "resource", "rlcompleter",
    "runpy", "sched", "secrets", "select", "selectors", "shelve", "shlex", "shutil",
    "signal", "site", "smtpd", "smtplib", "sndhdr", "socket", "socketserver", "spwd",
    "sqlite3", "ssl", "stat", "statistics", "string", "stringprep", "struct",
    "subprocess", "sunau", "symtable", "sys", "sysconfig", "syslog", "tabnanny",
    "tarfile", "telnetlib", "tempfile", "termios", "test", "textwrap", "threading",
    "time", "timeit", "tkinter", "token", "tokenize", "tomllib", "trace", "traceback",
    "tracemalloc", "tty", "turtle", "turtledemo", "types", "typing", "unicodedata",
    "unittest", "urllib", "uu", "uuid", "venv", "warnings", "wave", "weakref",
    "webbrowser", "winreg", "winsound", "wsgiref", "xdrlib", "xml", "xmlrpc",
    "zipapp", "zipfile", "zipimport", "zlib", "zoneinfo", "__future__",
}
STDLIB_ALL = STDLIB_BASE | set(getattr(sys, "stdlib_module_names", ()))

IMPORT_TO_PKG = {
    "cv2": "opencv-python",
    "pil": "pillow",
    "yaml": "pyyaml",
    "sklearn": "scikit-learn",
    "skimage": "scikit-image",
    "bs4": "beautifulsoup4",
    "bio": "biopython",
    "dateutil": "python-dateutil",
    "dotenv": "python-dotenv",
    "crypto": "pycryptodome",
    "fitz": "pymupdf",
    "docx": "python-docx",
    "pptx": "python-pptx",
    "attr": "attrs",
    "git": "gitpython",
    "serial": "pyserial",
    "usb": "pyusb",
    "wx": "wxpython",
    "pkg_resources": "setuptools",
}
ALT_PACKAGES = {
    "opencv-python": {"opencv-python", "opencv-python-headless", "opencv-contrib-python"},
    "pillow": {"pillow", "pillow-simd"},
    "pytorch": {"torch", "pytorch"},
    "torch": {"torch", "pytorch"},
}
PLATFORM_LOCKED_PKGS = {
    "pywin32": "Windows-only",
    "win32api": "Windows-only",
    "wmi": "Windows-only",
    "pywinpty": "Windows-only",
    "pyobjc": "macOS-only",
    "pyobjc-core": "macOS-only",
    "uvloop": "Unix-only",
    "triton": "Linux/CUDA-specific",
    "bitsandbytes": "CUDA/platform-specific",
    "flash-attn": "Linux/CUDA-specific",
    "xformers": "CUDA/platform-specific",
    "nvidia-cublas-cu12": "Linux/CUDA-specific",
    "nvidia-cuda-runtime-cu12": "Linux/CUDA-specific",
}
LOCAL_DEP_RE = re.compile(r"(?i)(?:file://|[A-Za-z]:\\|/Users/|/home/)")
REQ_SPEC_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*(.*)$")


def issue(severity, code, path=None, line=None, message="", hint=""):
    return {
        "severity": severity,
        "code": code,
        "path": path,
        "line": line,
        "message": message,
        "hint": hint,
    }


def norm_pkg(name):
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def parse_req_entry(raw_line, source, lineno, is_conda=False):
    line = raw_line.split("#", 1)[0].strip()
    if not line:
        return None
    if line.startswith(("-r ", "--requirement ", "-c ", "--constraint ", "-i ", "--index-url", "--extra-index-url", "--find-links", "-f ")):
        return None
    # Split environment marker
    marker = ""
    if ";" in line:
        line, marker = line.split(";", 1)
        line = line.strip()
        marker = marker.strip()

    # Editable / direct URL / VCS / local path
    if line.startswith(("-e ", "--editable ")):
        line = re.sub(r"^(?:-e|--editable)\s+", "", line).strip()

    if LOCAL_DEP_RE.search(line) or line.startswith(("./", "../", "/")):
        pkg_guess = norm_pkg(line.split("@", 1)[0].strip()) if "@" in line else Path(line).stem.lower()
        return {
            "pkg": pkg_guess or "local-dep", "raw": raw_line.strip(), "spec": line,
            "exact": None, "pinned": False, "kind": "local", "marker": marker,
            "source": source, "line": lineno,
        }

    if "git+" in line or "hg+" in line or "svn+" in line:
        pkg_part = ""
        url_part = line
        if "@" in line and not line.startswith(("git+", "hg+", "svn+")):
            pkg_part, url_part = line.split("@", 1)
            pkg_part = pkg_part.strip()
            url_part = url_part.strip()
        # Check whether VCS URL pins a commit SHA or tag
        after_scheme = url_part.split("://", 1)[-1]
        ref = after_scheme.split("@", 1)[1].split("#", 1)[0] if "@" in after_scheme else ""
        vcs_pinned = bool(ref and ref.lower() not in {"main", "master", "head", "dev", "develop"})
        if not pkg_part:
            egg = re.search(r"#egg=([A-Za-z0-9._-]+)", url_part)
            base_url = url_part.split("#", 1)[0].split("@", 1)[0]
            pkg_part = egg.group(1) if egg else base_url.rstrip("/").split("/")[-1].replace(".git", "")
        return {
            "pkg": norm_pkg(pkg_part), "raw": raw_line.strip(), "spec": url_part,
            "exact": ref if vcs_pinned else None, "pinned": vcs_pinned, "kind": "vcs",
            "marker": marker, "source": source, "line": lineno,
        }

    if " @ " in line:
        pkg_part, rest = line.split(" @ ", 1)
        if LOCAL_DEP_RE.search(rest):
            return {
                "pkg": norm_pkg(pkg_part), "raw": raw_line.strip(), "spec": rest.strip(),
                "exact": None, "pinned": False, "kind": "local", "marker": marker,
                "source": source, "line": lineno,
            }

    match = REQ_SPEC_RE.match(line)
    if not match:
        return None
    pkg = norm_pkg(match.group(1))
    spec = match.group(2).strip()
    exact = None
    pinned = False
    if is_conda:
        # conda allows pkg=1.2.3 or pkg==1.2.3
        m_eq = re.match(r"^==?\s*([0-9][A-Za-z0-9.*+-]*)$", spec)
        if m_eq:
            val = m_eq.group(1)
            if "*" not in val:
                exact = val
                pinned = True
    else:
        m_eq = re.match(r"^==\s*([0-9][A-Za-z0-9.+-]*)$", spec)
        if m_eq:
            exact = m_eq.group(1)
            pinned = True
    return {
        "pkg": pkg, "raw": raw_line.strip(), "spec": spec,
        "exact": exact, "pinned": pinned, "kind": "pkg", "marker": marker,
        "source": source, "line": lineno,
    }


def parse_requirements_file(path, rel):
    deps = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8-sig", errors="replace").splitlines(), start=1):
        entry = parse_req_entry(line, rel, lineno, is_conda=False)
        if entry:
            deps.append(entry)
    return deps


def parse_environment_yml(path, rel):
    deps = []
    python_ver = None
    in_deps = False
    in_pip = False
    deps_indent = -1
    pip_indent = -1
    for lineno, raw in enumerate(path.read_text(encoding="utf-8-sig", errors="replace").splitlines(), start=1):
        stripped = raw.split("#", 1)[0].rstrip()
        if not stripped.strip():
            continue
        indent = len(stripped) - len(stripped.lstrip(" "))
        content = stripped.strip()
        if re.match(r"^dependencies\s*:", content):
            in_deps = True
            in_pip = False
            deps_indent = indent
            continue
        if in_deps and indent <= deps_indent and not content.startswith("-"):
            in_deps = False
            in_pip = False
        if not in_deps:
            continue
        if re.match(r"^-\s*pip\s*:", content):
            in_pip = True
            pip_indent = indent
            continue
        if in_pip and indent <= pip_indent:
            in_pip = False
        if content.startswith("-"):
            item = content[1:].strip().strip('"').strip("'")
            if not item or item == "pip":
                continue
            if not in_pip and re.match(r"^python\s*(?:==?|[<>!~]=?)\s*\S+", item, re.IGNORECASE):
                python_ver = item
                continue
            entry = parse_req_entry(item, rel, lineno, is_conda=(not in_pip))
            if entry:
                deps.append(entry)
    return deps, python_ver


def parse_pyproject_toml(path, rel):
    """Lightweight stdlib parser for [project] requires-python and dependencies."""
    deps = []
    python_ver = None
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    section = ""
    in_deps_list = False
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        sec_m = re.match(r"^\[([^\]]+)\]$", line)
        if sec_m:
            section = sec_m.group(1).strip().lower()
            in_deps_list = False
            continue
        if section == "project":
            rp_m = re.match(r'^requires-python\s*=\s*["\']([^"\']+)["\']', line)
            if rp_m:
                python_ver = rp_m.group(1).strip()
                continue
            if re.match(r"^dependencies\s*=\s*\[", line):
                in_deps_list = True
                for item in re.findall(r'["\']([^"\']+)["\']', line.split("[", 1)[1]):
                    entry = parse_req_entry(item, rel, lineno, is_conda=False)
                    if entry:
                        deps.append(entry)
                if "]" in line:
                    in_deps_list = False
                continue
            if in_deps_list:
                for item in re.findall(r'["\']([^"\']+)["\']', line):
                    entry = parse_req_entry(item, rel, lineno, is_conda=False)
                    if entry:
                        deps.append(entry)
                if "]" in line:
                    in_deps_list = False
    return deps, python_ver


def collect_local_modules(root):
    local = set()
    for p in root.rglob("*.py"):
        rel_parts = p.relative_to(root).parts
        if any(part in SKIP_DIRS for part in rel_parts[:-1]):
            continue
        if len(rel_parts) == 1:
            local.add(p.stem.lower())
        else:
            local.add(rel_parts[0].lower())
            if rel_parts[0].lower() == "src" and len(rel_parts) >= 2:
                local.add(Path(rel_parts[1]).stem.lower())
    return local


def collect_imports(root):
    imports = {}  # mod_lower -> list of (rel_path, lineno)
    py_files = []
    for p in sorted(root.rglob("*.py")):
        rel_parts = p.relative_to(root).parts
        if any(part in SKIP_DIRS for part in rel_parts[:-1]):
            continue
        if any(part == "tests" for part in rel_parts[:-1]):
            continue
        rel = p.relative_to(root).as_posix()
        py_files.append(rel)
        try:
            tree = ast.parse(p.read_text(encoding="utf-8-sig", errors="replace"), filename=rel)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    imports.setdefault(top, []).append((rel, node.lineno))
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                top = node.module.split(".", 1)[0]
                imports.setdefault(top, []).append((rel, node.lineno))
    return py_files, imports


def audit_repo(target):
    root = Path(target)
    if not root.exists() or not root.is_dir():
        raise ValueError(f"project directory not found: {root}")

    issues = []
    all_deps = []
    dep_files = []
    python_versions = []

    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(root).parts
        if any(part in SKIP_DIRS for part in rel_parts[:-1]):
            continue
        rel = p.relative_to(root).as_posix()
        lname = p.name.lower()
        if re.match(r"^requirements.*\.txt$", lname):
            dep_files.append(rel)
            all_deps.extend(parse_requirements_file(p, rel))
        elif lname in {"environment.yml", "environment.yaml"}:
            dep_files.append(rel)
            d, pv = parse_environment_yml(p, rel)
            all_deps.extend(d)
            if pv:
                python_versions.append((rel, pv))
        elif lname == "pyproject.toml":
            dep_files.append(rel)
            d, pv = parse_pyproject_toml(p, rel)
            all_deps.extend(d)
            if pv:
                python_versions.append((rel, pv))
        elif lname == ".python-version":
            pv = p.read_text(encoding="utf-8-sig", errors="replace").strip()
            if pv:
                python_versions.append((rel, pv))
        elif lname == "dockerfile":
            txt = p.read_text(encoding="utf-8-sig", errors="replace")
            m = re.search(r"(?im)^FROM\s+python:([0-9]+\.[0-9]+[^\s]*)", txt)
            if m:
                python_versions.append((rel, f"python:{m.group(1)}"))

    py_files, raw_imports = collect_imports(root)
    if not dep_files and not py_files:
        raise ValueError(f"no Python files or dependency manifests found under: {root}")

    if not dep_files:
        issues.append(issue(
            "ERROR", "NO_DEPENDENCY_MANIFEST", root.name, None,
            "no requirements.txt, pyproject.toml, or environment.yml found",
            "Add a pinned dependency manifest so experiments can be reproduced.",
        ))

    if not python_versions:
        issues.append(issue(
            "WARN", "MISSING_PYTHON_VERSION", root.name, None,
            "no Python version declared (requires-python, .python-version, environment.yml, or Dockerfile)",
            "Declare the tested Python version (e.g. requires-python = '>=3.9,<3.13' or .python-version).",
        ))

    # Per-file duplicate check & per-entry checks
    seen_per_file = {}
    pkg_exact_versions = {}  # pkg -> dict[exact_ver -> list[(source, line)]]
    declared_pkgs = set()

    for dep in all_deps:
        pkg = dep["pkg"]
        src = dep["source"]
        line = dep["line"]
        declared_pkgs.add(pkg)
        if pkg in ALT_PACKAGES:
            declared_pkgs.update(ALT_PACKAGES[pkg])

        key_dup = (src, pkg)
        if key_dup in seen_per_file:
            issues.append(issue(
                "WARN", "DUPLICATE_DEPENDENCY", src, line,
                f"package '{pkg}' is declared multiple times in {src} (first at line {seen_per_file[key_dup]})",
                "Keep a single canonical specification per package in each manifest.",
            ))
        else:
            seen_per_file[key_dup] = line

        if dep["kind"] == "local":
            issues.append(issue(
                "ERROR", "LOCAL_FILE_DEP", src, line,
                f"local/machine-specific dependency path: {dep['raw']}",
                "Replace local paths with published package versions or relative editable install instructions.",
            ))
        elif dep["kind"] == "vcs" and not dep["pinned"]:
            issues.append(issue(
                "WARN", "UNPINNED_VCS_DEP", src, line,
                f"VCS dependency '{pkg}' is not pinned to a commit SHA or tag: {dep['raw']}",
                "Pin VCS dependencies with @<commit-sha> or @<tag>.",
            ))
        elif dep["kind"] == "pkg" and not dep["pinned"]:
            issues.append(issue(
                "WARN", "UNPINNED_DEPENDENCY", src, line,
                f"package '{pkg}' has no exact version pin ({dep['raw']})",
                "Pin exact versions (==) in a lockfile or requirements file for reproducibility.",
            ))

        if pkg in PLATFORM_LOCKED_PKGS and not dep["marker"]:
            issues.append(issue(
                "WARN", "PLATFORM_SPECIFIC_DEP", src, line,
                f"platform-specific package '{pkg}' ({PLATFORM_LOCKED_PKGS[pkg]}) lacks an environment marker",
                "Guard with a PEP 508 marker (e.g. '; sys_platform == \"linux\"') or move to an optional extra.",
            ))

        if dep["exact"]:
            pkg_exact_versions.setdefault(pkg, {}).setdefault(dep["exact"], []).append((src, line))

    # Cross-file / intra-file exact version conflicts
    for pkg, ver_map in sorted(pkg_exact_versions.items()):
        if len(ver_map) > 1:
            parts = [f"{v} ({', '.join(f'{s}:{l}' for s, l in locs)})" for v, locs in sorted(ver_map.items())]
            issues.append(issue(
                "ERROR", "VERSION_CONFLICT", pkg, None,
                f"conflicting exact versions for '{pkg}': " + " vs ".join(parts),
                "Align exact versions across requirements.txt, pyproject.toml, and environment.yml.",
            ))

    # Compare AST imports against declared packages
    local_mods = collect_local_modules(root)
    used_pkgs = set()
    for mod, locs in sorted(raw_imports.items()):
        ml = mod.lower()
        if mod in STDLIB_ALL or ml in STDLIB_ALL or ml in local_mods:
            continue
        mapped = norm_pkg(IMPORT_TO_PKG.get(ml, ml))
        candidates = ALT_PACKAGES.get(mapped, {mapped, norm_pkg(ml)})
        if candidates & declared_pkgs:
            used_pkgs.update(candidates & declared_pkgs)
        else:
            first_rel, first_line = locs[0]
            issues.append(issue(
                "ERROR", "UNDECLARED_IMPORT", first_rel, first_line,
                f"imported module '{mod}' (expected package '{mapped}') is not declared in any manifest",
                f"Add '{mapped}' with a pinned version to your dependency file.",
            ))

    # Unused declared dependencies (INFO only)
    for dep in all_deps:
        pkg = dep["pkg"]
        if pkg == "python" or dep["kind"] == "local":
            continue
        if pkg not in used_pkgs and not (ALT_PACKAGES.get(pkg, set()) & used_pkgs):
            issues.append(issue(
                "INFO", "UNUSED_DEPENDENCY", dep["source"], dep["line"],
                f"declared package '{pkg}' was not directly imported in scanned .py files",
                "Verify if it is a CLI tool, test plugin, or runtime backend; remove if obsolete.",
            ))

    issues.sort(key=lambda item: (SEV_ORDER[item["severity"]], item.get("path") or "", item.get("line") or 0, item["code"]))
    counts = {sev: sum(1 for item in issues if item["severity"] == sev) for sev in SEV_ORDER}
    return {
        "summary": {
            "repo": root.name,
            "manifests": len(dep_files),
            "python_files": len(py_files),
            "declared_entries": len(all_deps),
            "python_versions": [f"{s}: {v}" for s, v in python_versions],
            "errors": counts["ERROR"],
            "warnings": counts["WARN"],
            "infos": counts["INFO"],
        },
        "dependencies": all_deps,
        "issues": issues,
    }


def render_matrix_csv(report):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["package", "source", "line", "kind", "spec", "exact_version", "pinned", "marker"])
    for dep in report["dependencies"]:
        writer.writerow([
            dep["pkg"], dep["source"], dep["line"], dep["kind"], dep["spec"],
            dep["exact"] or "", "yes" if dep["pinned"] else "no", dep["marker"],
        ])
    return buf.getvalue()


def render_html(report):
    def h(val):
        return escape(str(val), quote=True)

    s = report["summary"]
    py_disp = ", ".join(s["python_versions"]) if s["python_versions"] else "not declared"
    head = (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>EnvAudit · Environment Report</title><style>"
        "*{box-sizing:border-box}body{margin:0 auto;padding:5vw 4vw;max-width:1040px;"
        "font:15px/1.55 system-ui,sans-serif;color:#1e2a2d;background:#faf8f2}"
        "header{font:bold 13px/1.2 ui-monospace,Consolas,monospace;letter-spacing:2.4px;color:#0b6158}"
        "h1{font:normal clamp(28px,5vw,44px) Georgia,serif;margin:18px 0 6px}p{color:#58686b}"
        ".cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin:22px 0}"
        ".card{background:#fff;border:1px solid #e2ded2;border-radius:10px;padding:14px 16px}"
        ".card b{display:block;font:700 28px/1.1 Georgia,serif;margin-bottom:4px}"
        ".card span{font:600 11px ui-monospace,Consolas,monospace;color:#6a787a}"
        ".card.ERROR b{color:#b23a2a}.card.WARN b{color:#9a6a00}section{margin:30px 0}"
        "h2{font:normal 24px Georgia,serif}"
        "table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #e2ded2;font-size:14px}"
        "th,td{padding:9px;border-bottom:1px solid #ece8dc;text-align:left;vertical-align:top}"
        "th{background:#f1eee4;font:600 11px ui-monospace,Consolas,monospace;text-transform:uppercase;color:#526265}"
        ".badge{display:inline-block;padding:2px 7px;border-radius:999px;font:700 11px ui-monospace,Consolas,monospace}"
        ".badge.ERROR{background:#f7dfd9;color:#9c2f20}.badge.WARN{background:#f6ecd0;color:#7c5600}"
        ".badge.INFO{background:#e1ebf5;color:#275278}"
        "code{font-family:ui-monospace,Consolas,monospace;word-break:break-all}"
        ".note{background:#fff;border-left:3px solid #0b6158;padding:12px 16px;margin:18px 0;color:#4c5c5f}"
        ".table-wrap{overflow-x:auto}@media(max-width:760px){th,td{padding:7px;font-size:12px}}</style>"
        "<header>◩ &nbsp; ENV AUDIT &nbsp; / &nbsp; DEPENDENCY REPORT</header>"
        "<h1>Can another machine reproduce this environment?</h1>"
        f"<p>Repo <b>{h(s['repo'])}</b> · manifests <b>{s['manifests']}</b> · python files <b>{s['python_files']}</b> · "
        f"Python version <b>{h(py_disp)}</b></p>"
    )
    cards = (
        '<div class="cards">'
        f'<div class="card ERROR"><b>{s["errors"]}</b><span>ERROR</span></div>'
        f'<div class="card WARN"><b>{s["warnings"]}</b><span>WARN</span></div>'
        f'<div class="card"><b>{s["infos"]}</b><span>INFO</span></div>'
        f'<div class="card"><b>{s["declared_entries"]}</b><span>DEPS</span></div>'
        "</div>"
    )
    rows = "".join(
        f'<tr><td><span class="badge {h(i["severity"])}">{h(i["severity"])}</span></td>'
        f'<td><code>{h(i["code"])}</code></td>'
        f'<td><code>{h(i.get("path") or "—")}{":" + str(i["line"]) if i.get("line") else ""}</code></td>'
        f'<td>{h(i["message"])}</td><td>{h(i["hint"])}</td></tr>'
        for i in report["issues"]
    )
    table = (
        '<section><h2>Findings</h2><div class="table-wrap"><table><thead><tr>'
        "<th>Severity</th><th>Code</th><th>Location</th><th>Finding</th><th>Fix Hint</th>"
        "</tr></thead><tbody>"
        + (rows or '<tr><td colspan="5">No dependency or reproducibility issues found.</td></tr>')
        + "</tbody></table></div></section>"
    )
    tail = (
        '<div class="note">Static manifest and AST import audit only. It does not solve transitive '
        "dependency graphs, contact PyPI/conda, or run code in the target project. Test installation "
        "in a clean virtual environment before release."
        "<br><br>仅做静态依赖清单与源码 AST 导入审计；不解析传递依赖、不联网查询仓库、也不执行目标代码。"
        "正式发布前请在干净虚拟环境中验证安装。</div></html>"
    )
    return head + cards + table + tail


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    audit_p = sub.add_parser("audit", help="audit a Python research project for dependency/reproducibility issues")
    audit_p.add_argument("repo", type=Path, help="project directory to scan")
    audit_p.add_argument("--out", type=Path, default=Path("out"), help="output report directory")
    args = parser.parse_args(argv)
    try:
        report = audit_repo(args.repo)
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "deps_matrix.csv").write_text(render_matrix_csv(report), encoding="utf-8")
        (args.out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (args.out / "report.html").write_text(render_html(report), encoding="utf-8")
        s = report["summary"]
        print(
            f"REPO {s['repo']}  MANIFESTS {s['manifests']}  DEPS {s['declared_entries']}  "
            f"ERROR {s['errors']}  WARN {s['warnings']}  INFO {s['infos']}"
        )
        for item in report["issues"]:
            loc = f"{item['path']}:{item['line']}" if item.get("path") and item.get("line") else (item.get("path") or "-")
            print(f"  {item['severity']:<5} {item['code']} {loc} — {item['message']}")
        if s["errors"]:
            return 2
        if s["warnings"]:
            return 1
        return 0
    except (OSError, ValueError) as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
