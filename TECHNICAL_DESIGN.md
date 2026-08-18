# 荒诞问题研究所技术设计

## 1. 文档目的

本文定义 `absurd-research-lab` 的可实现行为、状态、数据口径、调度算法、脚本边界和跨平台策略。产品需求以 [PRD.md](PRD.md) 为准，组件关系以 [ARCHITECTURE.md](ARCHITECTURE.md) 为准。

首版采用“开放 Agent Skill + 无依赖本地控制脚本 + 宿主平台执行能力”的结构。核心 Skill 负责语义判断和研究；本地脚本负责确定性的计量、选题校验、状态转换和报告数据；Codex、Claude Code、WorkBuddy、千问办公或 Qwen Code 负责实际模型调用、子智能体和等待。

## 2. 关键技术结论

### 2.1 不能只靠提示词保证精确 Token

模型的单次输出长度、推理 Token、失败请求和工具调用具有不确定性。单纯要求“正好使用 N Token”不能形成可靠控制。因此严格模式必须满足：

1. 宿主或供应商在每轮后返回权威用量；
2. 下一轮启动前能够读取剩余量；
3. 能够限制下一轮最大预算或将任务拆小；
4. 能够停止新请求并等待在途请求结算；
5. 所有并行请求在发起前完成预算预留。

缺少任一条件时，运行进入 `estimate-only`，仍可完成研究，但不能宣称命中 ±5%。

### 2.2 4000 万 Token 是累计任务，不是单上下文

运行被拆成多个研究分支、轮次和检查点。单次请求遵守宿主模型的上下文和输出上限；累计账本独立于任何单次会话。分支完成后只把结构化摘要和必要证据交给综合者，原始内容作为运行产物保存或丢弃，避免把全部历史重复塞回上下文。

累计账本包含本次运行的所有模型调用：命题生成、候选批评、试研究、校准、正式分支、子智能体讨论、综合和最终报告。只有本地脚本计算、文件读写和计划等待不计入模型 Token。

### 2.3 跨平台采用能力协商

核心 Skill 不写死 `spawn_agent`、`Task`、`@skill` 等专有名称。启动时先形成能力表：

```json
{
  "platform": "detected-or-user-declared",
  "authoritative_usage": true,
  "subagents": true,
  "max_parallel_agents": 4,
  "durable_state": true,
  "scheduled_wait": false,
  "local_python": true,
  "web_research": false
}
```

Skill 根据能力表选路；能力未知时使用最保守模式。

## 3. 目录设计

```text
repository-root/
├── PRD.md
├── TECHNICAL_DESIGN.md
├── ARCHITECTURE.md
├── SELF_REVIEW.md
├── README.md
├── LICENSE
├── install.py
├── absurd-research-lab/
│   ├── SKILL.md
│   ├── agents/
│   │   └── openai.yaml
│   ├── scripts/
│   │   └── lab.py
│   └── references/
│       ├── topic-protocol.md
│       ├── scheduling-protocol.md
│       ├── research-protocol.md
│       ├── output-contract.md
│       └── platform-compatibility.md
└── tests/
    └── test_lab.py
```

设计选择：

- `SKILL.md` 只保存触发条件、主流程、强制边界和引用导航；
- 细节按用途拆入一层 `references/`，避免加载无关内容；
- 所有确定性逻辑集中到一个标准库脚本 `lab.py`，减少安装和调用复杂度；
- 平台专属元数据只放在 `agents/openai.yaml`，其他平台可以安全忽略；
- 仓库根目录保存面向人类的安装与设计文档，不把它们塞进 Skill 上下文。

## 4. 运行模式

### 4.1 `strict-metered`

进入条件：

- 每轮有权威 `total_tokens`，或有权威 `input_tokens` 与 `output_tokens`；
- 用量明细可以关联到唯一事件；
- 可在每轮或每批次之间重新调度；
- 预计吞吐在用户并发上限内可满足截止时间。

成功条件：

- `settled_total_tokens` 位于 `[0.95T, 1.05T]`；
- 没有未结算或未知用量；
- 完成时间不超过绝对截止点；
- 研究报告与执行报告均生成。

时间窗口 70%～90%是优先目标，不是超过截止时间也要凑够时长的理由。若 Token 已进入区间但时间早于 70%，可以进入透明的 `planned_wait`，但绝不能因此越过截止点或破坏恢复能力。

### 4.2 `estimate-only`

进入条件：宿主只提供输出文本或估算计数。

行为：

- 使用宿主估算或本地估算更新进度；
- 仍执行时间节奏和内容质量控制；
- 报告显示估算方法、误差来源和不可验收项；
- 最终状态使用 `completed-estimated`，不使用 `succeeded-strict`。

### 4.3 `plan-only`

进入条件：平台既不提供权威用量，也无法可靠执行长任务，或可行性检查失败。

行为：只生成候选命题、研究计划、预算分配和不可执行原因，不主动制造调用。

## 5. 运行状态机

```mermaid
stateDiagram-v2
    [*] --> drafted
    drafted --> capability_checked
    capability_checked --> rejected: 不可行
    capability_checked --> topic_generation: 可执行
    topic_generation --> topic_selected
    topic_selected --> pilot
    pilot --> topic_generation: 试研究失败
    pilot --> calibrated: 试研究通过
    calibrated --> rejected: 吞吐不可行
    calibrated --> running: 准入通过
    running --> planned_wait: Token 领先时间
    planned_wait --> running
    running --> converging: 接近目标区间
    converging --> awaiting_window: Token 已达标但时间过早
    awaiting_window --> finalizing
    converging --> finalizing
    finalizing --> succeeded_strict
    finalizing --> completed_estimated
    running --> paused: 用户暂停或可恢复中断
    paused --> capability_checked: 恢复并重算
    running --> stopped: 取消、遥测丢失、截止或错误
    stopped --> reported
    rejected --> reported
    succeeded_strict --> reported
    completed_estimated --> reported
    reported --> [*]
```

所有状态转换写入追加式事件日志。终态为：

- `succeeded-strict`
- `completed-estimated`
- `rejected-infeasible`
- `stopped-deadline`
- `stopped-telemetry`
- `cancelled`
- `failed`

## 6. 数据模型

### 6.1 Manifest

```json
{
  "schema_version": "1.0",
  "run_id": "arl_20260810_ab12cd34",
  "usage_class": "synthetic-absurd-research",
  "skill_version": "1.0.0",
  "created_at": "2026-08-10T00:00:00Z",
  "run_started_at": "2026-08-10T00:00:00Z",
  "seed": 123456789,
  "target_total_tokens": 100000,
  "tolerance_pct": 0.05,
  "token_lower": 95000,
  "token_upper": 105000,
  "max_duration_seconds": 7200,
  "time_window": {
    "lower_ratio": 0.70,
    "ideal_ratio": 0.80,
    "upper_ratio": 0.90
  },
  "max_agents": 8,
  "mode": "strict-metered",
  "platform": "codex",
  "topic": null,
  "topic_history": [],
  "phase_budgets": {}
}
```

Manifest 创建后关键预算字段不可直接修改。需要改变 Token、时间或容差时创建新运行，避免旧事件与新目标混账。

`run_started_at` 在 `init` 成功创建清单时确定。所有时间比例都从该时间计算，选题、试研究、等待、综合和报告均包含在用户给定的最长时间中。

### 6.2 State

```json
{
  "status": "running",
  "phase": "cross-examination",
  "started_at": "2026-08-10T00:00:00Z",
  "updated_at": "2026-08-10T01:02:00Z",
  "finished_at": null,
  "settled_total_tokens": 64120,
  "estimated_total_tokens": 0,
  "reserved_total_tokens": 8000,
  "uncertain_total_tokens": 0,
  "request_count": 27,
  "active_agents": 3,
  "max_observed_agents": 5,
  "last_advice": {}
}
```

首版通过事件日志扫描判断事件 ID 幂等，不在 State 中复制一份无限增长的 ID 列表。未来在事件量需要时可以增加紧凑索引，但事件日志仍是可审计来源。

### 6.3 Usage event

```json
{
  "event_id": "provider-response-id-or-generated-uuid",
  "type": "usage_settled",
  "timestamp": "2026-08-10T01:02:00Z",
  "agent_id": "critic-2",
  "phase": "cross-examination",
  "source": "authoritative",
  "input_tokens": 1200,
  "output_tokens": 800,
  "total_tokens": 2000,
  "cached_input_tokens": 300,
  "reasoning_output_tokens": 250
}
```

结算规则：

```text
if total_tokens exists:
    settled_increment = total_tokens
else:
    settled_increment = input_tokens + output_tokens
```

`cached_input_tokens` 与 `reasoning_output_tokens` 只保存为明细，永不加到 `settled_increment`。

## 7. Token 预算算法

### 7.1 基础区间

```text
lower = floor(T × 0.95)
upper = ceil(T × 1.05)
accounted = settled + estimated
remaining_to_lower = max(0, lower - accounted)
remaining_to_upper = max(0, upper - accounted - reserved - uncertain)
```

任何新分支的最大预算不得超过 `remaining_to_upper`。并行启动时，所有分支先原子化预留再启动；结算后释放未使用预留。

其中 `settled` 只包含提供方给出的权威计数，`estimated` 只用于非严格模式，`uncertain` 表示连可靠估算都没有、只能登记保守上界的调用。严格模式一旦出现后两者就停止运行并给出不可验证终态，不能用估算值伪装成 ±5% 的达标结果。

### 7.2 阶段预算

默认初始分配：

| 阶段 | 目标比例 | 说明 |
|---|---:|---|
| 命题生成与筛选 | 2% | 大量候选、评分和批评 |
| 试研究与校准 | 3% | 验证题目深度和实际吞吐 |
| 规则与假说 | 15% | 世界规则、概念定义、竞争假说 |
| 案例与分支研究 | 35% | 正常、边界、极端与反事实案例 |
| 交叉质询 | 25% | 支持方、反对方和方法审查 |
| 现实映射 | 10% | 与真实行为、组织或技术问题连接 |
| 综合与报告 | 10% | 结论、少数意见和执行报告 |

这是初始配额而非固定消费命令。命题生成与试研究已经消耗的权威 Token 计入总目标。未使用配额可在有新研究价值时重新分配，但综合与报告的最低预留不得被早期阶段占用。

### 7.3 接近目标时的颗粒度控制

设最近若干结算事件的中位总量为 `median_request_tokens`：

- 剩余上界大于其中位数 10 倍：正常批次；
- 介于 3～10 倍：缩小分支预算并减少并发；
- 介于 1～3 倍：只允许小型反证或综合任务；
- 小于 1 倍：停止新研究请求，使用已预留的最终化任务；
- 已进入下界：禁止新的探索分支。

如果宿主不能限制单轮预算，严格模式的安全颗粒度由 canary 证明；无法证明时不得进入严格模式。

## 8. 时间与并发算法

### 8.1 目标速率

设：

- `T`：目标 Token；
- `D`：绝对时长秒数；
- `E = 0.8D`：理想完成时间；
- `S`：已结算 Token；
- `t`：已经过有效墙钟时间；
- `r_agent`：校准得到的单智能体 Token/秒中位数；
- `Amax`：用户和平台上限的较小值。

```text
required_rate = max(0, T - S) / max(1, E - t)
required_agents = ceil(required_rate / max(epsilon, r_agent))
chosen_agents = clamp(required_agents, 1, Amax)
```

校准采用实际完成的试研究事件，不使用厂商宣传速度。若样本不足，给估计值加安全折扣，避免乐观准入。

### 8.2 进度误差

```text
accounted = settled + estimated
token_progress = accounted / T
time_progress_to_ideal = elapsed / E
progress_error = token_progress - time_progress_to_ideal
```

- `progress_error < -0.10`：明显落后，扩大并行或提高分支预算；
- `-0.10 <= error <= 0.10`：保持；
- `error > 0.10`：明显领先，缩小并行；
- Token 已进入下界且时间比例 < 0.70：进入 `planned_wait`；
- 时间比例 >= 0.90：强制收束；
- 时间比例 >= 1.00：停止新请求并报告截止。

阈值采用滞回，避免并行度在边界附近来回抖动。连续两个检查点满足扩缩容条件后才改变并发，紧急截止情况除外。

### 8.3 透明等待

控制脚本只给出 `wait_until` 或 `recheck_after_seconds` 建议，不自行执行不可中断的数分钟休眠。宿主应使用其调度、监控或可恢复等待能力；没有这类能力时，以不超过 60 秒的检查周期保存状态。

### 8.4 可行性判断

```text
max_projected_tokens_by_deadline =
    settled + conservative_agent_rate × Amax × remaining_seconds
```

如果该值低于 `token_lower`，严格运行不可行。若只能在 90%～100%时间段达到，则状态为 `at-risk`；如果在 90%前可以达到，则准入。

可行性结论只约束本次可观察条件。速率限制、服务中断或模型行为变化仍可能使已准入任务失败，最终报告必须保留真实原因。

## 9. 命题生成与选择

### 9.1 生成原则

- 每次运行由模型现场生成候选，不保存可抽取题库；
- 随机种子用于批次差异、决选抽样和可复现，不直接映射固定标题；
- 候选生成分成多个相互独立的小批次，减少单批次风格坍缩；
- 后一批必须避开前一批的主要名词、句式和冲突结构；
- 最近运行历史只用于排重。

### 9.2 候选格式

```json
{
  "title": "一行可理解的荒诞命题",
  "why_care": "一句具体、非套话的关心理由",
  "opposing_answers": ["可辩护答案 A", "可辩护答案 B"],
  "scores": {
    "curiosity": 8.5,
    "humor": 7.5,
    "hidden_meaning": 8.0,
    "research_depth": 8.5,
    "novelty": 8.0,
    "clarity": 9.0
  }
}
```

本地脚本验证字段、范围、硬门槛和加权分数。语义真实性仍由模型批评者负责，脚本不假装理解笑点。

### 9.3 加权随机决选

1. 过滤不合格候选；
2. 按总分排序取前 3～5 名；
3. 使用 `max(score - 7, 0.1)` 作为权重；
4. 使用运行种子进行确定性加权随机；
5. 把候选集哈希与选择索引写入 Manifest。

这样保留高质量下的意外性，避免永远选择最稳妥的第一名。

## 10. 研究编排协议

### 10.1 阶段输出契约

每个研究任务必须返回：

- `branch_id`
- `question`
- `new_claims`
- `supporting_reasoning`
- `counterexamples`
- `uncertainties`
- `links_to_other_branches`
- `recommended_next_questions`
- `summary`

不得通过逐字公开隐藏思维过程来证明消耗。输出的是可检查的论点、证据和反证。

### 10.2 增量价值门槛

创建新分支前必须指出它至少新增一项：

- 新立场；
- 新边界条件；
- 新反例；
- 新角色利益；
- 新现实映射；
- 对已有结论的新攻击；
- 对冲突观点的新综合。

如果无法说明新增价值，调度器不应为该分支分配预算。

### 10.3 并行隔离

并行角色只能共享：命题、世界规则、当前核心争议、各自任务和输出契约。不要把其他角色的预期结论泄露给它，以保留独立性。综合者在所有分支完成后再读取结构化摘要和必要原文。

## 11. `lab.py` 命令接口

首版使用一个 Python 标准库 CLI：

### 11.1 `init`

```text
python scripts/lab.py init RUN_DIR \
  --target-tokens 100000 \
  --duration-minutes 120 \
  --max-agents 8 \
  --mode strict-metered
```

行为：校验边界，创建 Manifest、State 和事件日志；不产生模型调用。

### 11.2 `select-topic`

```text
python scripts/lab.py select-topic RUN_DIR --candidates candidates.json
```

行为：校验评分、过滤候选、按种子加权选择并写入 Manifest。没有合格候选时返回非零状态。

### 11.3 `record-pilot`

```text
python scripts/lab.py record-pilot RUN_DIR \
  --event-id PILOT_ID \
  --outcome accept \
  --summary "形成了多组冲突立场、边界案例和现实映射"
```

行为：接受或驳回试研究。驳回时把当前命题写入历史并重新开放选题，但此前用量继续保留在同一总账；接受后才允许完成执行模式。

### 11.4 `record-usage`

```text
python scripts/lab.py record-usage RUN_DIR \
  --event-id EVENT_ID \
  --agent-id critic-1 \
  --phase cross-examination \
  --total-tokens 2048 \
  --source authoritative
```

行为：幂等结算、追加事件、更新状态。也支持 `--input-tokens` 与 `--output-tokens` 组合。

### 11.5 `advise`

```text
python scripts/lab.py advise RUN_DIR --agent-rate 18.2 --platform-max-agents 4
```

返回 JSON 建议：运行模式、所需并行度、选择并行度、每分支预算、是否等待、是否收束、是否可行以及原因。

### 11.6 `status`

输出人类可读或 JSON 的当前进度、剩余区间、时间比例和终止风险。

### 11.7 `finish`

在严格模式下检查权威用量、未知事件、Token 区间和截止时间；在估算模式下仍要求每次调用至少有可靠估算，完全未知时停止。执行模式还要求命题存在、试研究已接受且研究报告已经写入。默认不允许把不合格运行强行标记为成功。

### 11.8 `report`

从 Manifest、State 和事件生成 Markdown 执行报告；可以附加研究报告路径，但不修改研究正文。

## 12. 文件一致性与恢复

### 12.1 写入策略

- 每条 CLI 命令先通过运行目录同级的原子锁文件取得互斥权，再执行读取、校验、追加事件和重建状态；
- 锁等待有明确超时，超过陈旧阈值的崩溃残留锁可以恢复；
- JSON 状态先写同目录临时文件，再原子替换；
- JSONL 事件只追加；
- 每个事件先检查唯一 ID；
- 时间使用带时区的 UTC ISO 8601；
- 整数 Token 使用 Python 无符号语义校验，拒绝负数和浮点数。

### 12.2 恢复流程

1. 读取 Manifest 并验证 schema；
2. 重放事件日志得到派生状态；
3. 对比保存的 State；
4. 不一致时以可验证事件为准并记录 `state_rebuilt`；
5. 重新检测平台能力和剩余时间；
6. 截止已过则只允许报告；
7. 用量存在未知区间则不能恢复严格执行。

## 13. 平台适配

### 13.1 Codex

- 安装到个人或项目 Skill 目录；
- 使用标准 `SKILL.md`；
- `agents/openai.yaml` 只提供名称、简介和默认提示；
- 子智能体、长任务和用量是否可见以当前运行环境为准；
- 不假设所有 Codex 表面都提供相同工具。

### 13.2 Claude Code

- 复制到 `~/.claude/skills/absurd-research-lab/` 或项目 `.claude/skills/`；
- 核心 frontmatter 不使用只在 Claude CLI 支持的专有字段；
- 若宿主能启动子智能体，则按能力表并行；否则串行。

### 13.3 WorkBuddy

- 通过产品的本地 Skill 包导入界面安装；
- 核心目录保持 `SKILL.md + scripts + references`；
- 若本地 Python 或用量遥测不可用，退化为纯指令和估算模式。

### 13.4 千问办公 QwenWork

- 可通过 GitHub 地址、上传文件夹或复制到 `~/.qwenworkcn/skills/` 安装；
- 不依赖 QwenWork 专属 UI；
- 没有脚本执行能力时，由 Agent 在对话中维护简化账本，最终明确为估算模式。

### 13.5 Qwen Code

- 复制到 `~/.qwen/skills/absurd-research-lab/` 或项目 `.qwen/skills/`；
- 不使用 Qwen 专属 `priority` 等可选 frontmatter，保持核心规范交集。

## 14. 安装与打包

仓库提供 `install.py`，只执行本地文件复制，不联网、不修改 shell 配置、不安装依赖。支持：

- `--target codex`
- `--target claude-code`
- `--target qwen-code`
- `--target qwenwork`
- `--dest PATH`

WorkBuddy 推荐下载仓库 release 中的 Skill ZIP 后通过 UI 导入；`--dest` 可用于用户明确知道本机 Skill 目录的情况。

安装器必须：

- 拒绝覆盖非本项目目录，除非显式 `--force`；
- 复制前显示源和目标；
- 忽略测试与设计文档，只复制 Skill 目录；
- 不读取或写入 API Key；
- 支持 dry-run。

## 15. 测试策略

### 15.1 单元测试

- Token 上下界与 1 万/4000 万边界；
- 时间窗口计算；
- `total_tokens` 优先级与明细不重复；
- 负值、缺失值和估算来源校验；
- 事件幂等；
- 候选评分、硬门槛、加权随机可复现；
- 并行度计算、不可行判断和收束建议；
- 严格模式与估算模式终态；
- 报告固定合成标记。

### 15.2 故障测试

- 用量遥测丢失；
- 在途预留逼近上界；
- 时间已过截止点；
- 状态文件损坏但事件完整；
- 重复事件；
- 没有合格命题；
- 平台并发上限突然下降。

### 15.3 Skill 结构测试

- 官方 `quick_validate.py`；
- 开放 `skills-ref`（若本机可用）；
- `SKILL.md` 少于 500 行；
- 所有直接引用文件存在；
- `agents/openai.yaml` 与 Skill 名称和默认提示一致；
- Python 语法编译和 `unittest` 全部通过。

### 15.4 不执行真实大额消耗

仓库测试使用模拟 usage 事件，不发起真实模型调用。任何 1 万以上的真实运行属于用户安装后的显式行为，不能作为安装或 CI 的副作用。

## 16. 已知限制

1. Skill 无法让不提供用量遥测的订阅式 UI 变成精确计量系统。
2. 平台的子智能体数量、速率限制和长任务保持能力可能随版本或账号变化。
3. 即使通过准入，服务中断和输出随机性仍可能造成未命中；报告必须反映真实结果。
4. 计划等待只能帮助接近时间窗口，不能增加研究价值或 Token。
5. 首版控制脚本不直接调用任何模型 API；实际调用由宿主 Agent 完成。
6. 首版不计算价格，不做模型推荐，不尝试绕过供应商限制。

## 17. 后续扩展

- 经用户单独授权后增加官方 API adapter；
- 读取供应商响应事件自动结算 usage；
- 增加可视化进度面板；
- 使用历史运行训练更准确的吞吐预测器；
- 增加语义重复检测和命题风格多样性评估；
- 为公开 Skill 市场生成平台专属打包元数据，但保持核心 `SKILL.md` 单一来源。
