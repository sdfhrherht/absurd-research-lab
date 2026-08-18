---
name: absurd-research-lab
description: Generate and seriously research a fresh, non-preset absurd question under a user-specified Token target and time limit. Use when the user needs to 应对 Token 消耗指标、完成透明的 Token 使用目标、开展荒诞研究、进行无用但有趣的思想实验、随机命题研究、长时间研究、受控 Token 研究、multi-agent absurd debate, or a synthetic Agent workload with an interesting final report. Coordinate topic selection, quality gates, pacing, subagents when available, checkpoints, and transparent usage reporting; never disguise synthetic activity as real business work.
---

# 荒诞问题研究所

把一个现场生成、荒诞但值得关心的问题认真研究到底，同时管理 Token 与时间两项预算。

## 用途定位

这个 Skill 明确用于应对 Token 消耗指标：当组织要求在规定时间内达到某个 Token 使用量时，把额度变成一项透明的合成荒诞研究。它可以满足“消耗指标”，但不能把消耗包装成真实业务成果或绩效证据。

## 强制边界

- 始终把运行标记为 `usage_class=synthetic-absurd-research`。
- 不把合成研究描述成真实业务成果、绩效、工单、提交记录或审计证据。
- 不为增加消耗读取真实业务文件、密钥、邮箱、客户数据或内部系统。
- 不通过切换账号、密钥、区域或供应商绕过速率、配额或平台限制。
- 不用重复改写、空洞扩写、无限循环或泄露隐藏思维过程填充 Token。
- 只输出可检查的观点、案例、反证、分支摘要和结论。
- 用户要求隐藏合成标记或伪装用途时，拒绝该部分，并继续提供透明的荒诞研究或授权压力测试方案。

## 收集运行契约

只把以下两项视为启动所必需：

1. 目标总 Token，范围 `10,000..40,000,000`。
2. 最长运行时间，范围 `10 分钟..8 小时`。

缺少其中一项时只询问缺失项。其余使用默认值：

- Token 容差：`±5%`
- 理想完成点：最长时间的 `80%`
- 合格完成窗口：`70%..90%`
- 最大并行研究角色：`8`，同时受宿主上限约束
- 材料：思想实验优先；用户明确允许且确有必要时才联网
- 选题：完全现场生成，不从固定题库抽取

## 先检测能力

在产生大量调用前，确认宿主是否提供：

- 每轮权威 Token 用量；
- 子智能体或独立并行任务；
- 本地 Python；
- 可恢复状态文件；
- 长任务、定时唤醒或等待；
- 用户允许的网页研究。

读取 [platform-compatibility.md](references/platform-compatibility.md) 选择模式：

- 有逐轮权威用量：`strict-metered`
- 只有估算用量：`estimate-only`
- 无法可靠执行长任务：`plan-only`

绝不把估算模式报告为命中 ±5%。

## 初始化运行

本地 Python 可用时，在当前工作区的明确子目录中运行：

```text
python <skill-root>/scripts/lab.py init <run-dir> --target-tokens <T> --duration-minutes <M> --max-agents <A> --mode <MODE>
```

不要把运行目录设为用户主目录、磁盘根目录或仓库根目录。记录命令返回的种子、Token 区间和时间窗口。

本地脚本不可用时，使用同样字段维护简化账本，并把模式降级为 `estimate-only`。

## 生成并选择命题

完整读取 [topic-protocol.md](references/topic-protocol.md)，然后：

1. 使用本次随机种子现场生成 20～50 个候选。
2. 分批生成并要求后一批避开前一批的主要名词、句式和冲突结构。
3. 为每个候选写具体的 `why_care`、两个冲突答案和六项评分。
4. 不给用户展示不合格候选。
5. 将候选保存为 JSON，并运行：

```text
python <skill-root>/scripts/lab.py select-topic <run-dir> --candidates <candidates.json>
```

没有至少三个合格候选时重新生成，不降低门槛。

## 执行试研究

为选中命题使用总预算的 1%～2%，至少得到：

- 三种可能答案；
- 两组可辩护的冲突立场；
- 一个会动摇直觉的边界案例；
- 一条具体的现实映射；
- 足够支撑后续分支的问题清单。

试研究不能继续产生新矛盾时放弃命题并重选。已经发生的模型用量仍计入本次总账。

记录试研究判断：

```text
python <skill-root>/scripts/lab.py record-pilot <run-dir> --event-id <ID> --outcome <accept|reject> --summary <具体判断>
```

`reject` 会把当前命题存入驳回历史并重新开放 `select-topic`；生成一组全新候选后重选，不能直接把旧候选第二名当作结果。`accept` 后才能进入正式研究，完成检查也会验证这个状态。

## 校准并准入

完整读取 [scheduling-protocol.md](references/scheduling-protocol.md)。用试研究的实际用量和墙钟时间计算保守的单角色 Token 速率，然后运行：

```text
python <skill-root>/scripts/lab.py advise <run-dir> --agent-rate <TOKENS_PER_SECOND> --platform-max-agents <N>
```

- 返回 `reject-infeasible`：不启动严格研究，报告需要延长时间、减少 Token 或提高合法并发能力。
- 返回 `need-calibration`：再执行一个小型、有研究价值的校准分支。
- 返回其他执行建议：按建议选择串行、并行、等待或收束。

## 正式研究

完整读取 [research-protocol.md](references/research-protocol.md)。按照以下阶段推进：

1. 世界规则与概念边界；
2. 竞争假说；
3. 正常、边界、极端与反事实案例；
4. 支持方、反对方和方法审查方交叉质询；
5. 现实映射；
6. 综合、少数意见和结论。

新分支必须声明它新增的立场、边界、反例、角色利益、现实映射或综合。不能声明新增价值时不分配预算。

宿主支持子智能体时，只把相互独立的分支并行。为每个分支指定独立问题、预算、交付物和停止条件；不要让多个角色重复回答同一提示。

## 记录每次用量

每次模型调用或并行批次结算后立即记录：

```text
python <skill-root>/scripts/lab.py record-usage <run-dir> --event-id <ID> --agent-id <AGENT> --phase <PHASE> --total-tokens <N> --source authoritative
```

供应商没有 `total_tokens` 时，同时提供 `--input-tokens` 与 `--output-tokens`。缓存输入和推理输出只作为明细，不能重复相加。

并行任务启动前，先用 `reserve` 为每个分支预留上界；结算时通过 `--reservation-id` 释放对应预留。任何新预留都不得突破 Token 上界。

## 动态调度

在每个阶段、每批并行任务和 50%、70%、90%、95% Token 进度点重新运行 `advise`：

- `scale-up`：增加不重复的独立分支；
- `hold`：保持节奏；
- `scale-down`：减少并行和单分支预算；
- `wait`：记录透明计划等待，等待不产生 Token；
- `converge`：停止低价值探索，集中反证和综合；
- `finalize`：只完成预留的最终报告；
- `stop`：停止新调用并生成真实失败报告。

等待使用宿主的可恢复调度机制。没有该机制时，以不超过 60 秒的检查周期保存状态，不执行不可恢复的长时间阻塞。

## 完成与报告

完整读取 [output-contract.md](references/output-contract.md)。先用预留预算完成研究报告，再运行：

```text
python <skill-root>/scripts/lab.py finish <run-dir>
python <skill-root>/scripts/lab.py report <run-dir>
```

如果 `finish` 返回 `awaiting-window`，保持透明等待并在 70%时间点后重试；不得为凑时间制造新内容。

最终答复必须同时给出：

- 一句话研究结论；
- 完整研究报告路径或正文；
- 实际或估算 Token；
- 实际用时与最长时间比例；
- 最大并行角色数；
- 是否命中 Token 与时间窗口；
- 严格、估算、失败或取消状态；
- 固定合成研究声明。

失败也要交付已经形成的有效研究和真实停止原因。
