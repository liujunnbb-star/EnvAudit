# EnvAudit · 科研 Python 环境与依赖复现审计器

“在我电脑上能跑”往往死在几个隐藏坑里：代码里 `import` 了库却忘写进依赖文件、`requirements.txt` 和 `environment.yml` 版本打架、依赖里写死了本机 wheel 路径，或者通用清单混进了 Windows/CUDA 专属包。

EnvAudit 是一个智能体 Skill 加离线 Python 静态审计器：在不执行任何目标代码、不联网的前提下，静态解析 `requirements*.txt`、`pyproject.toml`、`environment.yml`、`.python-version`、`Dockerfile` 与源码 AST 导入语句，输出依赖矩阵与风险报告。

## 一分钟体验

```sh
python skills/env-audit/scripts/env_audit.py audit demo/project --out demo/preview
```

合成项目（`demo/project/`）故意埋入了未声明的 `einops` 导入、跨文件 `numpy` 版本冲突（`1.26.4` vs `2.0.1`）、本机 `file:///` 路径依赖、未锁版本的包和 Git 分支引用、缺少平台标记的 `pywin32`、重复声明、缺失 Python 版本声明及未直接导入的依赖。检查结果为 **3 个 ERROR、5 个 WARN、3 个 INFO**，退出码为 `2`。输出：`deps_matrix.csv`、`report.json`、`report.html`。

## 让智能体使用

把 `skills/env-audit` 复制到 `$CODEX_HOME/skills`、`~/.codex/skills` 或 `.claude/skills`。然后：

> 用 $env-audit 静态审计这个科研代码仓库的 Python 导入、requirements.txt 和 environment.yml，找出缺失依赖、版本冲突和跨平台风险，不要自动安装包或改文件。

## 范围与限制

- 离线、只用 Python 3.9+ 标准库；绝不执行被审仓库代码，也不联网查询索引。
- 纯静态审计：不解析传递依赖冲突，也无法覆盖动态 `importlib` 加载；正式发布前请在干净虚拟环境中验证安装。

## 许可证

MIT。示例项目完全合成，不包含任何真实用户路径或凭证。
