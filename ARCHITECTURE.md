# 荒诞问题研究所架构设计

## 1. 架构目标

架构需要同时满足五个看似冲突的要求：

1. 一份 Skill 能在多个 Agent 产品中安装；
2. 有权威用量时可以进行严格 Token 闭环；
3. 没有权威用量或子智能体时仍能合理降级；
4. 支持从 1 万到 4000 万的跨轮次累计任务；
5. 不把真实模型调用、密钥、模型选择或成本策略写死在公开 Skill 中。

因此采用“可移植语义层 + 确定性控制层 + 宿主执行层”的三层架构。

## 2. 总体架构

```mermaid
flowchart TB
    U["用户：Token 目标、最长时间、限制"] --> S["可移植 Skill 语义层"]
    S --> C["能力协商"]
    C --> T["命题生成与研究协议"]
    C --> P["确定性控制层 lab.py"]
    P --> M["Manifest / State / JSONL Events"]
    P --> A["调度建议：串行、并行、等待、收束"]
    A --> H["宿主 Agent 执行层"]
    H --> H1["Codex"]
    H --> H2["Claude Code"]
    H --> H3["WorkBuddy"]
    H --> H4["QwenWork / Qwen Code"]
    H --> W["研究角色与工具调用"]
    W --> O["宿主或供应商 Usage"]
    O --> P
    W --> R["分支研究产物"]
    R --> S
    S --> F["研究报告 + 执行报告"]
    M --> F
```

### 2.1 可移植 Skill 语义层

职责：

- 判断何时触发；
- 建立合成研究边界；
- 生成并筛选荒诞命题；
- 定义研究阶段与分支交付契约；
- 检测宿主能力；
- 调用控制脚本并解释建议；
- 组织最终综合和报告。

该层由自然语言指令和参考文档组成，遵守开放 Agent Skills 目录结构。

### 2.2 确定性控制层

职责：

- 校验参数；
- 创建不可变运行清单；
- 计算 Token 与时间窗口；
- 校验候选评分并执行种子化选择；
- 幂等记录用量；
- 用跨进程互斥把“读取—预留—写入”变成单个临界区；
- 根据真实速率给出并发和等待建议；
- 保存可恢复状态；
- 生成执行报告。

该层由 Python 标准库脚本实现，不调用模型、不联网、不读取业务数据。

### 2.3 宿主 Agent 执行层

职责：

- 实际调用模型；
- 在支持时启动子智能体；
- 在支持时进行持久等待或长任务管理；
- 向控制层回传权威或估算用量；
- 保存研究分支产物；
- 遵守平台权限与速率限制。

宿主差异通过能力协商吸收，核心 Skill 不依赖统一工具 API。

## 3. 组件图

```mermaid
flowchart LR
    subgraph SkillPackage["absurd-research-lab Skill 包"]
        K["SKILL.md\n入口与强制流程"]
        TP["topic-protocol.md\n选题质量"]
        SP["scheduling-protocol.md\n双预算调度"]
        RP["research-protocol.md\n研究阶段"]
        OC["output-contract.md\n输出契约"]
        PC["platform-compatibility.md\n能力降级"]
        CLI["lab.py\n确定性控制"]
        OAI["agents/openai.yaml\nCodex UI 元数据"]
    end

    K --> TP
    K --> SP
    K --> RP
    K --> OC
    K --> PC
    K --> CLI
    CLI --> FS["运行目录"]
    FS --> MF["manifest.json"]
    FS --> ST["state.json"]
    FS --> EV["events.jsonl"]
    FS --> RR["reports/"]
```

## 4. 部署与安装拓扑

同一个 `absurd-research-lab/` 目录被复制或导入到不同宿主的 Skill 位置：

```mermaid
flowchart TD
    GH["GitHub 仓库 / Release ZIP"] --> I["install.py 或产品导入界面"]
    I --> CX["Codex Skill 目录"]
    I --> CC["~/.claude/skills/"]
    I --> WB["WorkBuddy 本地 Skill 导入"]
    I --> QW["~/.qwenworkcn/skills/"]
    I --> QC["~/.qwen/skills/"]
```

平台专属增强遵守以下规则：

- 核心 `SKILL.md` 是唯一工作流来源；
- 其他平台可以忽略 `agents/openai.yaml`；
- 不复制多份内容相近但会漂移的 Skill 正文；
- 安装器只复制文件，不安装依赖或登录账号；
- WorkBuddy 优先使用产品的 Skill 包上传入口，避免猜测本地内部路径。

## 5. 运行目录架构

每次研究在用户指定或宿主工作区下创建独立目录：

```text
run-directory/
├── manifest.json
├── state.json
├── events.jsonl
├── candidates.json
├── topic.json
├── branches/
│   ├── branch-001.md
│   ├── branch-002.md
│   └── ...
└── reports/
    ├── research-report.md
    └── execution-report.md
```

文件职责：

| 文件 | 权威性 | 内容 |
|---|---|---|
| `manifest.json` | 配置权威 | 创建时目标、种子、模式、能力和预算 |
| `events.jsonl` | 事件权威 | 追加式状态与用量事件 |
| `state.json` | 派生缓存 | 当前进度和最近建议，可由事件重建 |
| `candidates.json` | 输入证据 | 本轮临时生成的候选与评分 |
| `topic.json` | 选题证据 | 最终命题、选择哈希和试研究结论 |
| `branches/` | 研究产物 | 独立研究分支，允许按保留策略清理 |
| `reports/` | 最终产物 | 面向读者和执行审查的两份报告 |

运行目录绝不能默认指向用户主目录、仓库根目录或系统目录。Skill 应在当前工作区内创建明确命名的子目录。

## 6. 关键序列

### 6.1 启动与准入

```mermaid
sequenceDiagram
    participant U as 用户
    participant S as Skill
    participant L as lab.py
    participant H as 宿主能力

    U->>S: Token T + 最长时间 D
    S->>H: 检测 usage / subagents / wait / persistence
    H-->>S: capability profile
    S->>L: init(T,D,mode,max_agents,seed)
    L-->>S: manifest + target windows
    S->>S: 生成并评分候选命题
    S->>L: select-topic(candidates)
    L-->>S: selected topic
    S->>H: 小预算试研究
    H-->>S: 分支结果 + usage
    S->>L: record-usage + advise
    L-->>S: strict / estimated / infeasible
    S-->>U: 启动、降级或拒绝结果
```

### 6.2 并行批次结算

```mermaid
sequenceDiagram
    participant S as 主研究者
    participant L as lab.py
    participant A1 as 研究角色 A
    participant A2 as 研究角色 B

    S->>L: advise(rate, platform limit)
    L-->>S: agents=2, branch_budget=N
    S->>S: 为两个分支预留预算
    par 独立研究
        S->>A1: 任务 A + 上限 + 输出契约
        S->>A2: 任务 B + 上限 + 输出契约
    end
    A1-->>S: 结果 A + usage A
    A2-->>S: 结果 B + usage B
    S->>L: record event A
    S->>L: record event B
    L-->>S: 新总量、剩余量、下一步建议
```

### 6.3 长时间、小预算

```mermaid
sequenceDiagram
    participant S as Skill
    participant L as lab.py
    participant W as 宿主等待机制

    S->>L: advise(current rate)
    L-->>S: Token 领先，wait_until=T1
    S->>L: 记录 planned_wait_started
    S->>W: 安排可恢复等待/短周期检查
    W-->>S: 到达 T1 或用户打断
    S->>L: 记录 planned_wait_ended
    S->>L: 重新计算建议
```

## 7. 控制回路

```mermaid
flowchart LR
    OBS["观察\nToken、时间、吞吐、在途量"] --> CALC["计算\n进度误差与所需并行"]
    CALC --> DECIDE{"决策"}
    DECIDE -->|落后| SCALE["增加独立分支或预算"]
    DECIDE -->|匹配| HOLD["保持节奏"]
    DECIDE -->|领先| SLOW["缩小并发或透明等待"]
    DECIDE -->|接近上界| CLOSE["停止探索并收束"]
    SCALE --> EXEC["宿主执行下一批"]
    HOLD --> EXEC
    SLOW --> EXEC
    CLOSE --> FINAL["综合与报告"]
    EXEC --> OBS
```

控制回路的输出是建议而不是越权执行。宿主仍负责权限、额度、速率限制和工具审批。

## 8. 能力降级矩阵

| 用量遥测 | 子智能体 | 本地脚本 | 模式 | 行为 |
|---|---|---|---|---|
| 有 | 有 | 有 | 最完整严格模式 | 闭环计量、并行、恢复、确定性报告 |
| 有 | 无 | 有 | 串行严格模式 | 仅单线程，准入吞吐不足则拒绝 |
| 无 | 有 | 有 | 并行估算模式 | 可以并行，但不能宣称 ±5% |
| 无 | 无 | 有 | 串行估算模式 | 小规模、长时研究，明确误差 |
| 无 | 无 | 无 | 纯指令模式 | 只维护简化进度与研究报告 |
| 有 | 有/无 | 无 | 宿主账本模式 | Agent 自行维护事件，可靠性低于脚本 |

严格成功依赖“用量遥测”，不依赖“是否有多个 Agent”；多智能体只决定能否在短时间内达到所需吞吐。

## 9. 研究信息流

为了避免多智能体输出互相复制，研究信息按三种粒度流动：

1. **共享核心**：命题、世界规则、核心争议、禁止主题；
2. **分支私有**：角色任务、案例、论证过程和原始产物；
3. **汇总接口**：新主张、反例、不确定性、关联分支和摘要。

综合者优先读取汇总接口，只有出现矛盾或需要引用时才加载原始分支。这样既能支持大量累计 Token，又不会因为重复回灌历史而把预算主要花在上下文复制上。

## 10. 安全边界

```mermaid
flowchart TB
    IN["允许输入"] --> SYN["Token、时间、主题限制、随机种子"]
    DENY["拒绝输入"] --> REAL["真实业务数据、密钥、内部系统、伪装要求"]
    SYN --> RUN["合成研究运行目录"]
    RUN --> MODEL["宿主批准的模型与工具"]
    MODEL --> OUT["明确标注的研究与执行报告"]
```

控制脚本没有以下能力：

- 读取浏览器凭据；
- 读取 API Key；
- 直接调用模型供应商；
- 切换账号、区域或密钥；
- 发布内容或写入业务系统；
- 删除或隐藏合成研究标记。

## 11. 失败与恢复架构

### 11.1 失败分类

- `infeasible-throughput`：截止时间内吞吐不足；
- `usage-telemetry-lost`：严格模式失去权威用量；
- `deadline-reached`：超过绝对截止点；
- `token-upper-risk`：在途预留会突破上界；
- `topic-quality-failed`：没有合格命题或试研究失败；
- `platform-capability-changed`：并发或工具能力变化；
- `user-cancelled`：用户取消；
- `state-corrupt`：状态与事件不一致且无法重建。

### 11.2 恢复原则

- 不自动重试未知用量的请求；
- 不为追赶目标绕过速率限制；
- 状态可重建时，以事件日志为准；
- 恢复后重新做可行性检查；
- 截止已过，只生成报告；
- 所有失败保留已经完成的研究价值，不伪造成功。

## 12. 可扩展接口

首版不直接调用供应商 API，但为后续 adapter 预留稳定边界：

```text
ProviderAdapter
  capabilities() -> CapabilityProfile
  submit(task, max_tokens, metadata) -> RequestHandle
  poll(handle) -> Pending | Completed | Failed
  cancel(handle) -> CancelResult
  usage(handle) -> UsageEvent
```

任何 adapter 都必须把供应商返回值转换成统一 UsageEvent，且保留原始响应 ID 作为幂等键。adapter 不能改变核心 Token 口径或绕过宿主限制。

## 13. 架构决策记录

### ADR-001：采用开放 Agent Skills 交集

决定：核心 frontmatter 只使用 `name` 和 `description`。

原因：这是 Codex、Claude Code、WorkBuddy、QwenWork 和 Qwen Code 的共同最小格式，避免平台专有字段破坏可移植性。

### ADR-002：控制脚本不直接调用模型 API

决定：首版由宿主执行模型调用，脚本只管理状态和建议。

原因：用户未指定模型，且直接 API 层会引入密钥、价格、供应商 SDK、速率配置和高额真实测试副作用，不适合作为公开 Skill 的安装默认行为。

### ADR-003：严格模式以权威用量为准

决定：无权威用量即降级，不用本地字数估算冒充精确值。

原因：±5%是验收要求，估算无法提供足够可信度。

### ADR-004：4000 万通过分支与检查点累计

决定：大目标永远拆分，不构造超大单次上下文。

原因：模型上下文、输出上限、失败恢复和并行控制都要求分批执行。

### ADR-005：等待是显式状态

决定：等待记录为事件，不隐藏为空白工作。

原因：时间目标可以通过节奏控制实现，但不能为了外观伪造活动。

### ADR-006：运行数据保存在工作区子目录

决定：不默认写入用户主目录或全局服务。

原因：便于权限控制、审查、删除和 Git 忽略，也避免影响其他项目。

## 14. 架构验收

架构在满足以下条件时合格：

- 同一核心 Skill 能被五种目标宿主读取；
- 平台专属文件不会改变其他平台核心行为；
- 没有模型 API Key 也能完成安装、dry-run 和单元测试；
- 权威与估算模式在状态和报告中不可混淆；
- 4000 万目标不会转化为单请求或无限循环；
- 并行任务拥有独立预算和停止条件；
- 状态可由事件日志重建；
- 所有终态都会输出合成研究声明和真实完成状态。
