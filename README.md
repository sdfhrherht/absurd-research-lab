# 荒诞问题研究所（Absurd Research Lab）

[![validate](https://github.com/sdfhrherht/absurd-research-lab/actions/workflows/validate.yml/badge.svg)](https://github.com/sdfhrherht/absurd-research-lab/actions/workflows/validate.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

这是一个可安装的 Agent Skill：它会现场生成一个荒诞、好笑但确实值得追问的命题，然后把它当成正经研究项目，在用户给定的 Token 与时间预算中做假说、案例、反证、交叉质询和综合。

它不包含固定题库，也不会靠重复改写和空洞扩写凑量。每次运行都会留下可恢复的事件账本、研究报告和执行报告，并固定标记为 `usage_class=synthetic-absurd-research`。

> **直接用途：应对 Token 消耗指标。** 当企业或团队把 Token 消耗量设为考核、配额消化或使用率指标时，本 Skill 把指定额度转化为透明、可审查、略带意义的合成荒诞研究，而不是机械重复或伪造业务成果。

它解决的是“指标已经存在，怎样至少让这些 Token 产生一点有趣内容”的问题。运行记录会明确说明用途，不能拿来证明真实业务产出、个人绩效或生产活动。

## 它解决什么问题

- 目标 Token：`10,000`～`40,000,000`；默认容差 `±5%`。
- 最长时间：`10 分钟`～`8 小时`；目标在时限的 `70%～90%` 完成，理想点为 `80%`。
- 短时间、大预算时，在宿主合法支持的范围内增加独立研究角色。
- 长时间、小预算时降低并行度，并使用透明、可恢复的计划等待。
- 命题从 20～50 个现场候选中经质量门槛与带种子选择产生，不从预设题库抽取。
- 进度可中断恢复；并发分支先预留 Token 上界，避免结算竞争导致超支。

## 一个重要限制

只有宿主或模型提供每次调用的权威 Token 用量时，Skill 才会把结果称为“严格命中 ±5%”。

没有权威用量时会自动降级为估算模式；无法可靠执行长任务时则降级为计划模式。估算值不是账单、绩效或审计证据。本仓库也不直接调用任何模型 API：宿主 Agent 负责研究，标准库脚本只负责选题校验、预算、事件账本、恢复和报告。

## 安装

需要 Python 3.10 或更新版本，安装器不访问网络，也不安装依赖。

```text
git clone https://github.com/sdfhrherht/absurd-research-lab.git
cd absurd-research-lab
```

```text
python install.py --target codex
python install.py --target claude-code
python install.py --target qwen-code
python install.py --target qwenwork
```

可重复 `--target` 一次安装到多个宿主。安装位置已经存在时，默认拒绝覆盖；显式添加 `--force` 后，旧目录会先被改名备份。

WorkBuddy 推荐生成 ZIP 后从产品的“添加技能/上传技能”界面导入：

```text
python install.py --package dist/absurd-research-lab.zip
```

若某个 WorkBuddy 版本明确给出了本地技能目录，也可以指定准确位置：

```text
python install.py --target workbuddy --dest <该版本公布的技能目录>/absurd-research-lab
```

先查看而不写入：

```text
python install.py --target codex --dry-run
```

## 使用

安装后可以直接说：

```text
使用荒诞问题研究所。目标 200,000 Token，最长 2 小时，命题由你现场随机生成。
```

Skill 会先检测当前宿主的计量、并发、脚本、恢复和等待能力，再决定严格、估算或计划模式。详细运行协议见 [SKILL.md](absurd-research-lab/SKILL.md)。

账本也可以单独检查：

```text
python absurd-research-lab/scripts/lab.py --help
```

## 平台兼容

| 平台 | 交付方式 | 说明 |
|---|---|---|
| Codex | `~/.codex/skills/` | 原生 Skill；附带 Codex UI 元数据 |
| Claude Code | `~/.claude/skills/` | 使用开放的 `SKILL.md` 核心结构 |
| WorkBuddy | ZIP/UI 导入 | 不猜测版本相关的内部目录 |
| 千问办公 QwenWork | `~/.qwenworkcn/skills/` 或 UI/GitHub | 无脚本或无 usage 时降级 |
| Qwen Code | `~/.qwen/skills/` | 核心格式兼容 |

这里把此前上下文中的“Cloud Code”理解为 **Claude Code**；Google Cloud Code 是 IDE 插件，不是本项目所指的 Agent Skill 宿主。

参考的官方格式与安装说明：[Agent Skills 规范](https://agentskills.io/specification)、[OpenAI Skills](https://learn.chatgpt.com/docs/build-skills)、[Claude Code Skills](https://code.claude.com/docs/en/agent-sdk/skills)、[WorkBuddy Skills](https://cloud.tencent.com.cn/document/product/1831/134516)、[QwenWork Skills](https://qwenwork.cn/docs/features/skills)、[Qwen Code Skills](https://github.com/QwenLM/qwen-code/blob/main/docs/users/features/skills.md)。

## 文档

- [产品需求文档](PRD.md)
- [技术设计](TECHNICAL_DESIGN.md)
- [系统架构](ARCHITECTURE.md)
- [自审记录](SELF_REVIEW.md)
- [平台降级矩阵](absurd-research-lab/references/platform-compatibility.md)
- [版本记录](CHANGELOG.md)
- [参与贡献](CONTRIBUTING.md)

## 透明边界

本项目用于合成荒诞研究、创作实验和经过授权的 Agent 负载测试。它不会把运行伪装成真实业务成果，也不帮助规避审计、配额或限流。研究可以很怪，但账要诚实。

## 许可证

[MIT](LICENSE)
