# EnvAudit Checks & Exit Codes

## Supported Manifests

- `requirements*.txt`
- `pyproject.toml` (`[project]` `requires-python` and `dependencies`)
- `environment.yml` / `environment.yaml` (conda entries and nested `pip:` entries)
- `.python-version` and `Dockerfile` (`FROM python:...`)

## Finding Codes

| Severity | Code | Meaning |
|---|---|---|
| ERROR | `NO_DEPENDENCY_MANIFEST` | No Python dependency manifest found in project |
| ERROR | `UNDECLARED_IMPORT` | Top-level third-party AST import not declared in any manifest |
| ERROR | `VERSION_CONFLICT` | Conflicting exact pins for the same package across or within manifests |
| ERROR | `LOCAL_FILE_DEP` | Dependency points to a local filesystem path (`file://`, `C:\`, `/Users/`, `/home/`) |
| WARN | `UNPINNED_DEPENDENCY` | Package declared without an exact version pin (`==`) |
| WARN | `UNPINNED_VCS_DEP` | VCS dependency (`git+...`) without a pinned commit SHA or tag |
| WARN | `PLATFORM_SPECIFIC_DEP` | OS/CUDA-specific package (e.g. `pywin32`, `triton`, `pyobjc`) without an environment marker |
| WARN | `DUPLICATE_DEPENDENCY` | Same package listed multiple times in one manifest |
| WARN | `MISSING_PYTHON_VERSION` | No Python version requirement declared |
| INFO | `UNUSED_DEPENDENCY` | Declared package not directly imported in scanned `.py` files |

## Exit Codes

- `0`: clean (no ERROR or WARN; INFO allowed)
- `1`: WARN only
- `2`: ERROR or invalid input

## Limitations

- Pure static analysis; does not resolve transitive dependencies or query PyPI/conda indexes.
- Dynamic imports (`importlib.import_module`) and optional plugin packages require manual verification.
