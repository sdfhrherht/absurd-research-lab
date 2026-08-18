# 参与贡献

感谢你改进荒诞问题研究所。

## 开始之前

- 不要加入固定命题题库；命题应在运行时现场生成。
- 不要加入隐藏用途、伪造业务成果、规避限流或绕过配额的能力。
- 新增 Token 计量逻辑时，必须区分权威、估算和未知来源。
- 保持核心 Skill 可被不同 Agent 宿主读取，不在核心 frontmatter 中加入单一平台专属字段。

## 本地验证

```text
python -m py_compile install.py absurd-research-lab/scripts/lab.py
python -m unittest discover -s tests -v
python install.py --target codex --dry-run
```

提交修改时，请同时更新相关测试和 `CHANGELOG.md`。涉及行为变化时，也应同步更新 PRD、技术设计或架构文档。

## 报告问题

请提供：运行模式、Python 版本、宿主平台、最小复现命令、期望结果和去除敏感信息后的实际结果。不要上传 API 密钥、真实业务数据或完整供应商响应。
