# Token 与时间调度协议

## 双预算

设目标 Token 为 `T`，最长秒数为 `D`：

```text
token_lower = floor(0.95T)
token_upper = ceil(1.05T)
time_lower = 0.70D
time_ideal = 0.80D
time_upper = 0.90D
deadline = D
```

总时间从运行初始化开始，包含选题、试研究、等待、综合和报告。总 Token 包含本次运行的所有模型调用。

## 模式

- `strict-metered`：每轮有权威 usage，可以验收 ±5%。
- `estimate-only`：只有估算，只报告区间。
- `plan-only`：无法可靠运行，只提供计划。

严格模式一旦失去权威 usage，停止新调用并报告 `stopped-telemetry`。估算模式若连可靠估算都无法取得，同样停止，不能把未知用量当作零。

## 校准

用试研究得到保守单角色速率：

```text
observed_rate = settled_tokens / active_seconds
conservative_rate = observed_rate × 0.8
```

不要使用厂商宣传速度。样本异常时增加一个小型、有独立研究价值的校准分支。

## 准入

```text
max_by_deadline = settled
  + conservative_rate × effective_max_agents × remaining_seconds
```

- `max_by_deadline < token_lower`：拒绝严格运行。
- 只能在 90%～100%时段达到：标记 `at-risk`。
- 90%前能够达到：允许运行。
- 无权威 usage：只能估算模式。

不得通过切换账号、密钥、区域或供应商提高“可行性”。

## 并发

```text
required_rate = remaining_to_target / remaining_to_ideal
required_agents = ceil(required_rate / conservative_rate)
chosen_agents = clamp(required_agents, 1, effective_max_agents)
```

`effective_max_agents` 是用户上限、Skill 默认 8 和平台上限中的最小值。

每个并行分支必须有独立问题、Token 预留、输出契约和停止条件。启动前为全部分支预留上界；已计量、未知上界与在途预留之和不得超过 `token_upper`。

## 进度控制

```text
accounted = authoritative + estimated
token_progress = accounted / T
time_progress = elapsed / time_ideal
error = token_progress - time_progress
```

- `error < -0.10`：落后，增加不重复分支或分支预算。
- `-0.10..0.10`：保持。
- `error > 0.10`：领先，缩小并发。
- Token 已达下界且时间不足 70%：透明等待。
- 时间达到 90%：停止次要探索，强制收束。
- 时间达到 100%：停止新调用并报告。

连续两个普通检查点满足同一扩缩容条件后再改变并行，避免抖动；截止风险除外。

严格模式中 `estimated` 必须为零，因此 `accounted` 等于权威用量；估算模式必须单独披露估算部分。

## 预算颗粒度

接近 Token 上界时逐步缩小任务：

- 剩余量大于最近请求中位数 10 倍：正常批次；
- 3～10 倍：减少并行并缩小分支；
- 1～3 倍：只做小型反证或综合；
- 小于 1 倍：停止探索，只使用最终化预留；
- 已达下界：禁止新探索。

更多 Token 必须换来新的立场、边界、反例、角色利益、现实映射或综合，不能换来重复文字。

## 透明等待

等待只用于让完成时间接近目标窗口：

- 写入 `planned_wait_started` 和 `planned_wait_ended`；
- 不产生模型调用；
- 不制造伪造活动；
- 优先使用宿主可恢复的调度；
- 没有调度能力时，以不超过 60 秒的检查周期保存状态。

## 收束预留

默认至少为综合与报告保留目标的 10%。任何早期阶段不得消耗掉该最低预留。最终报告本身的模型 Token 也必须进入总账。
