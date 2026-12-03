# 贡献指南

感谢你对「信考讲练」的兴趣！

## 如何贡献

1. **Issue 优先**：发现 bug 或有新想法，先开 Issue 讨论，避免重复劳动。
2. **Fork & PR**：小型修复可直接提 PR；大型改动（如架构变更）请先开 Issue 确认方向。
3. **代码风格**：保持与现有代码一致的风格，关键逻辑加注释。

## 开发环境

```powershell
# 环境自检（会列出缺失项）
powershell -ExecutionPolicy Bypass -File .\tools\check-env.ps1

# 前端
cd desktop && npm install && npm run dev

# 内核（用项目虚拟环境，不用系统 Python）
.venv\Scripts\pip install -r requirements.txt -r core\requirements.txt
.venv\Scripts\python -m core.main --dev --port 8787
```

## 提交前检查

- [ ] 修改的 `.py` 文件能无错误运行
- [ ] 如改动判分逻辑，运行 `tools/diff_grade.py <题号>` 验证基线一致
- [ ] 版本号同步（`package.json` / `Cargo.toml` / `src/version.py` / `src/teacher/version.py`）
- [ ] 构建通过：`build-release.ps1` 或 `build-shell.ps1` 不报错

## 协议

所有贡献均遵循 [MIT License](LICENSE)。
