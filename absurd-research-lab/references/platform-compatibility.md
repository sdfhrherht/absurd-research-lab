# 平台兼容与降级

## 共同格式

核心目录遵守开放 Agent Skills 结构：`SKILL.md` 加可选 `scripts/`、`references/` 和 `assets/`。核心 frontmatter 只使用 `name` 与 `description`。

## 能力检测

不要只根据产品名称推断能力。每次运行确认：

| 能力 | 影响 |
|---|---|
| 权威逐轮 usage | 决定能否使用严格模式 |
| 子智能体/独立任务 | 决定短时大预算是否可行 |
| 平台并发上限 | 限制有效最大角色数 |
| 本地 Python | 决定能否使用确定性账本 |
| 可恢复状态 | 决定长任务中断后能否继续 |
| 调度/等待 | 决定能否透明接近时间窗口 |
| 网页研究 | 只有用户允许时才可用 |

未知能力按“不支持”处理。

## Codex

- 核心 Skill 原生兼容。
- `agents/openai.yaml` 提供 Codex UI 信息，其他平台可忽略。
- 不假设所有 Codex 表面都暴露相同的子智能体、长任务或 usage 工具。
- 按当前会话实际工具选择严格或降级模式。

## Claude Code

- 个人安装目录：`~/.claude/skills/absurd-research-lab/`
- 项目安装目录：`.claude/skills/absurd-research-lab/`
- 不在核心 frontmatter 使用 Claude 专属 `allowed-tools` 或 `context`。
- 有子智能体时并行；没有时串行并重新判断吞吐可行性。

## WorkBuddy

- 通过产品“添加技能/上传技能”导入完整 Skill 文件夹或 ZIP。
- 不猜测未公开或版本相关的内部目录。
- 本地脚本、并发和 usage 以产品实际暴露能力为准。
- 无 usage 时使用估算模式。

## 千问办公 QwenWork

- 个人目录：`~/.qwenworkcn/skills/absurd-research-lab/`
- 也可把 GitHub 地址交给 QwenWork 安装，或在技能界面上传文件。
- 没有脚本执行能力时维护简化账本并使用估算模式。

## Qwen Code

- 个人目录：`~/.qwen/skills/absurd-research-lab/`
- 项目目录：`.qwen/skills/absurd-research-lab/`
- 不依赖 Qwen 专属 `priority` 字段。

## “Cloud Code”说明

本项目把用户上下文中的 “Cloud Code” 解释为 **Claude Code**。Google Cloud Code 是开发环境插件，不是本项目所说的 Agent Skills 宿主，因此不列为原生支持平台。

## 降级矩阵

| Usage | 子智能体 | Python | 结果 |
|---|---|---|---|
| 有 | 有 | 有 | 完整严格模式 |
| 有 | 无 | 有 | 串行严格模式；吞吐不足则拒绝 |
| 无 | 有或无 | 有 | 估算模式 |
| 无 | 无 | 无 | 纯指令估算或计划模式 |

## 不变规则

- 无权威 usage 不宣称 ±5%。
- 无合法并发能力不伪造多个 Agent。
- 无可恢复等待能力不执行数分钟不可中断休眠。
- 平台拒绝或限流时不换账号、密钥或区域继续。
- 平台无法满足截止时间时明确报告不可行。
