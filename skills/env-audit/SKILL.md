---
name: env-audit
description: "Audit Python research repositories offline for environment reproducibility issues: undeclared AST imports, cross-file version conflicts between requirements.txt/pyproject.toml/environment.yml, local file wheel paths, unpinned packages or VCS refs, platform-locked dependencies without markers, duplicates, and missing Python versions. Use for 环境复现审计、依赖冲突检查、缺失依赖、锁版本检查、environment audit, dependency check, reproducibility."
---

# EnvAudit

Diagnose Python and ML environment dependency risks before handing off or open-sourcing a research repo.

1. Confirm the target project directory containing source `.py` files and dependency manifests (`requirements*.txt`, `pyproject.toml`, `environment.yml`, `.python-version`, `Dockerfile`).
2. Run the static offline audit (never executes target code):

   ```sh
   python "<skill>/scripts/env_audit.py" audit "<project-dir>" --out "<report-dir>"
   ```

   Outputs: `deps_matrix.csv`, `report.json`, `report.html`.
   Exit codes: `0` clean, `1` WARN only, `2` ERROR found or invalid input.
3. Resolve ERROR findings first: `UNDECLARED_IMPORT` (imported in code but missing from manifests), `VERSION_CONFLICT` (conflicting exact pins across manifests), `LOCAL_FILE_DEP`, and `NO_DEPENDENCY_MANIFEST`.
4. Resolve WARN findings next: `UNPINNED_DEPENDENCY`, `UNPINNED_VCS_DEP`, `PLATFORM_SPECIFIC_DEP` (add PEP 508 markers), `DUPLICATE_DEPENDENCY`, and `MISSING_PYTHON_VERSION`.
5. Treat `INFO UNUSED_DEPENDENCY` carefully because test plugins, CLI entry points, or dynamic backends may not appear in static AST imports. Do not install packages or modify manifests without user approval.

See [the check reference](references/checks.md).
