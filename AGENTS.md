# peakzig Development Rules

- 项目只包含问股、选股及其直接依赖；新增页面或路由前先确认是否属于这两条工作流。
- UI 视觉以 `DESIGN.md` 为准，保持迁移自 plutus 的主题、布局和共享组件。
- 后端代码使用 `peakzig.api`、`peakzig.core`、`peakzig.providers` 命名空间，不新增顶层 `src` 或平行数据源实现。
- 密钥只放在本地 `.env`，不得提交。
- Python 改动至少运行相关 pytest 与 `python -m py_compile`；Web 改动运行相关 Vitest、ESLint 和生产构建。
- 未经明确要求，不执行 git commit、tag 或 push。
