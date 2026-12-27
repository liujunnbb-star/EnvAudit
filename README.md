# EnvAudit

**"Works on my machine" usually breaks on an undeclared import, conflicting version pins across manifests, a hardcoded local wheel path, or a Windows/CUDA-only package leaking into a shared requirements file.**

EnvAudit is an agent skill and offline Python static auditor that parses `requirements*.txt`, `pyproject.toml`, `environment.yml`, `.python-version`, `Dockerfile`, and Python AST imports — without ever executing code in the target repository.

## Try it locally

```sh
python skills/env-audit/scripts/env_audit.py audit demo/project --out demo/preview
```

The synthetic project (`demo/project/`) deliberately includes an undeclared `einops` import, a `numpy` pin conflict (`1.26.4` in `requirements.txt` vs `2.0.1` in `environment.yml`), a local `file:///` wheel path, unpinned package and VCS specs, an unguarded `pywin32` package, duplicate entries, missing Python version metadata, and unused dependencies. It reports **3 ERROR, 5 WARN, 3 INFO** and exits with code `2`. Outputs: `deps_matrix.csv`, `report.json`, `report.html`.

## Use with an agent

Copy `skills/env-audit` into `$CODEX_HOME/skills`, `~/.codex/skills`, or `.claude/skills`. Then:

> Use $env-audit to statically audit this research codebase for undeclared imports, cross-file version conflicts, local wheel paths, and platform-locked dependencies. Do not install packages or edit files automatically.

## Scope and limitations

- Offline, Python 3.9+ standard library only; never executes target code or contacts PyPI/conda.
- Static check only: does not resolve transitive dependency trees or dynamic `importlib` calls.
- Verify installation in a clean virtual environment before release.

## License

MIT. The demo project is synthetic and contains no real user paths or credentials.
