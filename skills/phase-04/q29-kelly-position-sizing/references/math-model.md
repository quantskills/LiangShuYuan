# 数学模型与数值实现参考

## A. 决策变量与交易收益

第 i 次决策时 `E_i` 为账户权益，`P_i` 为计划入场成交参考价，`N_i` 为合约名义价值，`Q_i` 为标的绝对数量（按合约乘数折算为名义价值，不假定品种为 BTC），`h_i=N_i/E_i=Q_iP_i/E_i`。方向 `s_i` 取 +1 或 -1。`h_i` 与交易界面杠杆倍数 `lambda_i`、初始保证金占用率不同。

已完成且未提前强平的交易，其简化单位名义净收益定义：

```text
x_i = s_i * (P_exit_i - P_entry_i) / P_entry_i - c_fee_i - c_slippage_i - c_funding_i
```

上述 `c_*` 必须按「折算到入场名义额」的口径显式展开，否则最容易出现**双边手续费只算单边**（差 2 倍）和**成交价已含滑点又重复扣滑点**两类错误：

```text
c_fee_i      = f_in_i + f_out_i * (P_exit_i / P_entry_i)      # 两条腿都收，各自折算
c_slip_i     = s_i*(P_entry_i - P_ref_in_i)/P_ref_in_i
             - s_i*(P_exit_i  - P_ref_out_i)/P_ref_out_i      # 相对参考价，不是相对成交价
c_funding_i  = s_i * sum_t ( rate_t * mark_t / P_entry_i )     # 持有期内累加，付费为正
```

- 若下单以实际成交价记账，`c_slip_i` 必须强制取 0，不得再叠加。
- 若手续费按名义额单边收取 `f`，则 `c_fee ≈ 2f`（进出各一次）；把 `2f` 误算成 `f` 会让 Kelly 仓位系统性偏高。
- 数量级敏感性（本例 `x=[-0.02,0.01,0.03]`）：成本项整体平移 0bp / 5bp / 10bp / 20bp 时，`h_K` 分别为 **9.19 / 8.00 / 6.83 / 4.52**。也就是说 10bp 的口径误差就能让仓位变动 26%，成本定义必须写进配置而非隐含在代码里。

这里 `c_funding_i` 可正可负；该 `x_i` 应仅在交易完全结束且收益结算后用于统计估计。在订单规模影响滑点的情形，理论收益分布近似不能替代事件驱动回放。

在非重叠、无额外注资或提出资金的简化环境：

```text
E_{i+1} = E_i * (1 + h_i*x_i)
log(E_T/E_0) = sum_i log(1 + h_i*x_i)
```

同时持仓需按共享账户回放并统一占用保证金，不允许简单按相互独立交易复利。

## B. 五类理论仓位候选

**FR 固定风险**（`d_i` 为冻结规则下的事前损失距离，`c_i` 为成本预算，`g_i` 为风险缓冲）：

```text
h_FR,i = r_budget / (d_i + c_i + g_i)
```

若原规则无可执行止损，该式仅是事前风险预算代理，不保证最大损失。

**VOL 波动率目标**：

```text
h_VOL,i = sigma_target / sigma_hat_unit,i
```

分母为决策前、与分子相同采样与年化口径的单位名义仓位组合/策略收益波动率。保证估计周期与策略所持仓时间尺度一致。

- 若 `sigma_hat_unit` 来自**逐笔**收益、而 `sigma_target` 是**年化**目标，二者量纲不一致，偏差可达 `sqrt(年交易笔数)` 倍。必须先把逐笔收益按平均持仓时长换算到日频再年化，或直接使用时间加权收益序列。
- 策略暴露时间不均匀时（有大量空仓区间），逐笔口径会系统性高估风险、低估仓位；应在配置中声明采用哪一种口径。
- 波动为 0 或估计不可靠时需封顶或停用，不得除零。

**K 经典 Kelly**，有限情景 `x_j` 和仅由训练估计的 `p_hat_j`：

```text
maximize_h  sum_j p_hat_j * ln(1 + h*x_j)
subject to h >= 0, 1 + h*x_j > 0, h <= h_model_cap
```

要求收益的对数定义域严格可行。若所有可行 h 的目标均不超过 h=0 的零增长，最优仓位为 0。

`h_model_cap` 不能只取经验最差损失推出的边界 `1/max_j(-x_j)`——那等于假设「历史上没出现过更差的亏损」。必须叠加一层与经验支撑无关的破产上限：

```text
h_ruin = kappa / |x_stress|        # x_stress 取经验最差值的 2-3 倍或显式跳空情景
h_model_cap = min(交易所可得杠杆对应的上限, h_ruin)
```

例如 `kappa=0.5`（可承受损失 50% 权益）、`x_stress=-0.10` ⇒ `h_ruin=5`。本例 `h_K=9.19` 时最坏单笔亏损已达 **18.38%** 权益，一旦出现 −11% 的跳空即为爆仓；此层上限与 KL 球并列，KL 球**不能**替代它（见下方 KL 支撑集说明）。

**FK 分数 Kelly**：

```text
h_FK = gamma_FK * h_K ; 0 <= gamma_FK <= 1
```

`gamma_FK` 必须在验证期冻结。主 DRK 可以单独使用经验证得到的 `gamma_DRK`，但两者都要统一风险门控，且缩仓只允许生效一次（见 §D）。

**敞口匹配协议（DRK 对 FK 归因的前置条件）**

`delta` 与 `gamma_FK` 属于同一类「缩仓旋钮」：两者都能把杠杆压低。不做匹配时，「DRK 表现更好」很可能只是「杠杆更低」的同义反复，与分布鲁棒机制无关。因此必须：

```text
gamma*_FK = argmin_gamma | mean_t h_FK(gamma,t) - mean_t h_DRK(t) |    # 仅用验证期拟合，测试期冻结
```

- 以 `gamma*_FK` 作为 DRK 的对照基准，并报告 `mean_t h_DRK / mean_t h_K` 的平均比值，让读者直接看到 DRK 等价于多少倍 Kelly。
- 未做匹配、也未报告该比值时，只能得出「不同杠杆水平下的表现差异」，**不得**归因于鲁棒机制。
- `delta` 同样只允许在验证期按预先声明的准则选定一次，不得在测试期按表现反选或事后微调。

**DRK KL 分布鲁棒 Kelly**：

```text
U_delta = {p_j >= 0, sum p_j = 1, sum p_j*ln(p_j/p_hat_j) <= delta}
W(h) = min_{p in U_delta} sum_j p_j * ln(1 + h*x_j)
h_DRK = argmax_{h feasible} W(h)
```

`delta=0` 时退化为经验 Kelly。`p_hat_j` 的零权重使该结果不可由所写 KL 球赋予正概率；需预先确定分箱平滑法或加入独立压力情景，并如实记录。

**管线一致性**：K、FK、DRK 必须使用同一分布（`model_params.kelly_distribution`）。
K 用原始 x、DRK 用分箱中心会让 `delta=0` 时 `h_DRK≠h_K`，把分箱误差误读成鲁棒增量；
本实现默认 `binned`，`delta=0` 在 `sizer.sizes()` 层与 K 相等，并有回归测试锁定。

在 `p_hat_j>0`、内点解、`eta>0` 的条件下，固定 h 的最坏概率为：

```text
ell_j(h) = ln(1 + h*x_j)
p*_j(h) = p_hat_j*exp(-ell_j(h)/eta) / sum_k p_hat_k*exp(-ell_k(h)/eta)
```

通过 `KL(p* || p_hat) = delta` 求 `eta`；实现须用 log-sum-exp，避免指数溢出。若半径够大使最坏分布达到边界、或 `h=0` 时所有 `ell_j=0`，不得强行使用内点唯一解。

在最坏分布唯一且可微的内部点，外层一阶条件：

```text
W'(h) = sum_j p*_j(h)*x_j/(1+h*x_j) = 0
```

对每个固定 p，目标 `sum_j p_j*ln(1+h*x_j)` 关于 h 凹。但**「凹函数逐点下确界仍凹」不成立**，不能据此断言 `W` 凹：反例 `h` 与 `-h` 都凹，其逐点最小值 `-|h|` 不凹。

正确的论证走支撑函数：

```text
W(h) = min_{p in U} <p, ell(h)> = -max_{p in U} <p, -ell(h)> = -h_U(-ell(h))
```

`U` 是单纯形与 KL 球的交集（凸集），支撑函数 `h_U` 凸且单调增；`-ell_j(h) = -ln(1+h*x_j)` 关于 h 凸；凸函数与单调增凸函数复合仍凸，故 `W = -(凸)` 为凹。∎

因此：在 `W` 可微处对 `W'(h)` 二分即可得全局最优；在最坏分布不唯一处（如 `h=0`，或 `delta` 达到可达上界）`W'` 可能不存在，须改用次梯度而非假定可导。实现还需验证 KL 误差、概率和、梯度/边界以及网格一致性，不得只给 K 的解析根冒充 DRK。

**KL 半径的标定与敏感性（必须报告）**

`delta` 不是无量纲自由参数：其含义随分箱数 `k` 与训练样本量 `n` 变化，必须给出标定依据，不能只报一个数。

- **可达上界**：最坏情景为 `argmin_j x_j`，故对本目标而言 KL 球的可达半径上界是 `-ln(p_hat[argmin x])`。示例中 `x=-0.02`、`p_hat=0.4`，上界为 **0.9163**；单纯形上的最大可达值 `-ln(min_j p_hat_j)=1.2040` **不是**本目标的有效上界，用它判断边界会误判。`delta` 超过上界后 `p*` 退化为点质量、KL 约束失活，此时 `W(h)=ln(1+h*x_worst)`，最优仓位为 0。
- **量级起点**：`delta ≈ (k-1)/(2n)`（`k` 为分箱数，`n` 为训练样本数）。示例中 `k=3`、`n≈100` ⇒ `delta≈0.01`，与示例取值自洽，可作为校准起点。
- **临界半径**：存在 `delta_crit`，使 `h_DRK` 由正转为 0（即 `h→0+` 时稳健最坏均值 `E_{p*}[x]` 由正转负）。示例中 **`delta_crit = 0.018084`**：`delta=0.01`（仅为临界值的 0.55 倍）时 `h_DRK=2.361`，`delta=0.0181` 时已直接变为 0。仓位对 `delta` 呈刀锋式敏感。
- **必须交付**：`h_DRK(delta)` 的单调不增曲线（`delta=0` 端点应等于 `h_K`），并报告 `h_DRK` 落在 `(0, h_K)` 内部所对应的 `delta` 区间宽度。若该区间宽度不足标定值的约 2 倍（如本例），必须声明结论对 `delta` 标定不稳健，不得只报单一 `delta` 下的结果。

## C. 示例数字（教学例子，非历史实盘）

以下数字由 `scripts/sizing/models.py` 复算并被 `scripts/tests/test_math.py` 锁定，
文档与实现不一致时测试会失败。

```text
x      = [-0.02, +0.01, +0.03]
p_hat  = [0.4, 0.3, 0.3]
delta  = 0.01

h_K     ≈ 9.1921689071
h_DRK   ≈ 2.36084678
p_star  ≈ [0.46579408, 0.28436516, 0.24984076]     KL(p*||p_hat) = 0.0100000000
delta_crit ≈ 0.018084                              （h_DRK 由正转零处）
- ln(p_hat[argmin x]) = 0.9162907                   （本目标的可达半径上界）
- ln(min p_hat)       = 1.2039728                   （单纯形极值，**不是**本目标上界）
```

成本口径敏感性（`x` 整体平移，`p_hat` 不变）：

```text
+0bp  -> h_K = 9.19      +5bp  -> 8.00
+10bp -> h_K = 6.83      +20bp -> 4.52      (10bp 即 26% 仓位误差)
```

`h_K = 9.19` 的含义：最坏单笔亏损占权益 `9.19 × 0.02 = 18.38%`，
反向 `1/9.19 = 10.88%` 的跳空即归零。这就是为什么 `h_ruin` 必须独立存在。

### 示例二：只演示取整，不演示比较

给定 `L_max=2`、`im_rate=0.1`（对应界面杠杆 10）、`margin_buffer=0.3`、`mmr=0.005`，
交易所/账户硬约束为

```text
h_cap_exchange = min(L_max, buffer/im_rate, 1/(stress+mmr))
              = min(2, 3.0, 1/(0.15+0.005)=6.45) = 2
```

再取 `h_shrunk = h_DRK = 2.36085`，则 `h_pre = 2`。演示价 50,000、账户 1,000、
步长 0.001 时：`Q_raw = 2 × 1000 / 50000 = 0.04`，向下取整 `0.04`。

> **本节刻意不再把 `r/(d+c)` 写进门控。** 旧版示例用
> `min(h_DRK, 2, 1.5, r/(d+c)) = 0.47619` 作为"统一风控上限"，正是 §D 明令禁止的做法：
> 它会把 K 与 DRK 同时截到同一个常数，使五法比较退化为同一杠杆。
> 那种写法现在只保留在 `test_gate_collapse_warning` 里，作为**反例断言**存在。

### 示例三：delta 半径的标定

`delta` 不是无量纲自由参数。取渐近近似：在真实分布属于 KL 球内的假设下，
`2·n·KL(p*||p_hat) ~ χ²_{k-1}`，于是

```text
E[KL] ≈ (k-1) / (2n)
```

`k=3`、`n=100` ⇒ `delta ≈ 0.01`，与本例取值自洽。这只是**量级起点**，
不是最优点：`delta` 仍需在验证期按预先声明的准则选定一次。

必须同时报告两条判据：

1. `delta < delta_crit`，否则 `h_DRK ≡ 0`，研究问题退化为"别交易"；
2. 内部解区间宽度 `[0, delta_crit]` 应显著大于标定量级。若
   `delta_crit < 2·(k-1)/(2n)`，说明**连标定起点本身都已越界**，方法在该样本量下不可用。

本例 `delta_crit = 0.0181`、标定参考 `0.01`、宽度比 1.8 < 2 ⇒ 判据 2 **不通过**。
这不是瑕疵而是结论：**3 箱 / 100 样本下的 KL 鲁棒 Kelly 无法给出稳健的仓位建议**。
`scripts/sizing/models.py` 的 `delta_curve()` 把该判定实现为返回值字段 `robust`，
报告层直接引用，不允许人工改口。

## C2. 求解器规格（可执行部分）

`scripts/sizing/models.py` 是本节的参考实现。伪代码：

```text
solve_eta(ell, p_hat, delta):                 # 内层：KL 约束的对偶参数
    lo, hi = 1e-12, 1e12                      # KL 关于 eta 单减
    repeat 200 or until hi/lo - 1 < 1e-13:
        eta = sqrt(lo*hi)                     # 几何二分，跨 24 个数量级稳定
        p   = softmax(log p_hat - ell/eta)    # log-sum-exp，避免溢出
        if KL(p||p_hat) < delta: hi = eta
        else:                    lo = eta
    return p, eta

worst_case(h):
    return softmax(log p_hat - log1p(h*x)/eta)

W'(h) = sum_j p*_j(h) * x_j / (1 + h*x_j)     # 包络定理；h=0 处不可用

drk_h(delta, cap):
    if min_{p in U} E_p[x] <= 0: return 0      # delta >= delta_crit
    bisect h in (1e-12, cap) on sign of W'(h)  # W 凹 => 单减 => 全局最优
```

验收断言（每次求解都返回，报告层必须落盘）：

| 残差 | 期望 | 失败含义 |
|---|---|---|
| `dW` | `< 1e-8` | 一阶条件未满足，仓位不是最优 |
| `kl_residual` | `< 1e-10` | 内层没解到目标半径 |
| `prob_sum_residual` | `< 1e-12` | 概率没归一化 |
| `degenerate` | 记录布尔值 | 最坏分布退化为点质量，`W` 不可微 |

边界情形（必须显式处理，不得静默返回数字）：

- `delta = 0`：退化为经验 Kelly，`p* = p_hat`。
- `h = 0`：所有 `ell_j = 0`，最坏分布**不唯一**，`W'(0)` 不存在，须用方向导数
  `min_{p in U} E_p[x]` 判断。
- `delta >= delta_crit`：`h = 0` 是唯一最优，报告"无正仓位解"。
- `delta >= 可达半径`：`p*` 为点质量，KL 约束失活，`W(h) = ln(1+h·x_worst)`。
- `cap` 被触顶：返回 `status="at_cap"`，不得声称内点最优。
- `1 + h·x_j <= 0`：可行域收缩到 `0.9999/max|x_j|`，先于 `cap` 生效。


## D. 从理论比例到实际成交
## D. 从理论比例到实际成交

门控分三层，且缩仓系数**只允许生效一次**：

```text
h_shrunk       = gamma_model * h_theoretical      # FK 用 gamma_FK，DRK 用 gamma_DRK，FR/VOL/K 取 1
h_cap_exchange = min(L_max, h_initial_margin, h_mark_stress)   # 交易所/账户硬约束
h_pre          = min(h_shrunk, h_cap_exchange)
q_raw = h_pre * E / P_entry_ref
q_candidate = floor_to_exchange_step(q_raw)
```

> **识别性警告（实现必读）**
>
> 若把 `h_risk_budget = r/(d+c)` 再加进来作为对所有模型统一的硬上限，则它与 FR 模型同形——`g=0` 时两者完全相等。此时凡 `h_model > r/(d+c)` 的模型，执行仓位恒等于门控值，与 FR 的比值固定为 `(d+c+g)/(d+c)`，**与市场状态完全无关**。
>
> 后果是五法对比退化为「同一杠杆的常数倍」：样本外收益差异只反映杠杆倍数，不反映仓位规则优劣；而 H1（DRK 增长优于 FR）会被结构性封死——Kelly 类模型只能被截小、永远不能主动放大，而「有优势时加仓」正是 Kelly 机制的全部价值。
>
> 三种处理方式任选其一，并必须在研究方案中声明：
> (a) 门控只用交易所/账户硬约束，`r` 仅保留为 FR 自身的模型参数；
> (b) 保留账户级风险预算，但显式声明其为**外部约束**，同时报告 `gate_binding_rate` 与未触顶子样本的对照结果；
> (c) 采用**等风险匹配**：把各模型 `h` 缩放到同一预测 ES 或 σ 后再比较增长。

**聚合约束（并发持仓）**

单策略不等于不重叠持仓。Step 4 的 `h_i = N_i/E_i` 是逐笔定义的，若同一时刻有多个
信号，各自的上限相加会突破账户目标杠杆。因此门控必须多一层：

```text
h_cap_agg = (account_cap * E - existing_notional) / E
h_pre     = min(h_shrunk, h_cap_exchange, h_cap_agg)
```

同一时刻多个信号如何处理 `h_cap_agg`，必须事先声明且全模型一致：

- `pro_rata`（默认）：按原始意愿等比缩放，保证总和恰好等于上限；
- `priority`：先到先得，后来的信号被拒（`gate_reason="aggregate_cap"`）。

被聚合约束截断的信号必须在 `trades.csv` 记 `gate_reason`，并单独报告
`gate_binding_rate` 与**未触顶子样本**的结果。否则各模型的差异会混入
"谁先抢到额度"的执行噪声，而不是仓位规则的优劣。

真实执行按保证金档位、维持保证金、订单数量/名义额限制、标记价格压力测试等逐档核验。不满足则递减数量或拒绝委托，且在取整后复核，`h_executed = q_executed*P_actual/E_before`。若市价成交量影响滑点，必要时在候选数量与预计价格间进行迭代收敛。

对固定持仓数量 `q_t`，且未发生增减仓的结算区间：

```text
E_{t+1} = E_t + q_t*(mark_{t+1} - mark_t) - fee_{t+1} - funding_{t+1}
H_t = max_{u<=t} E_u
MDD_T = max_{t<=T}(1 - E_t/H_t)
```

孤立保证金下的强平价（`mmr` 为维持保证金率，按档位分段取值，`lambda` 为该档实际初始杠杆）：

```text
多头: P_liq = P_0 * (1 - 1/lambda) / (1 - mmr)
空头: P_liq = P_0 * (1 + 1/lambda) / (1 + mmr)
```

推导：多头权益 `E = q*P_0/lambda + q*(P - P_0)`，令 `E = q*P*mmr` 解出上式；空头对称。注意三点：(i) `mmr` 随名义额分档，必须查当时有效档位而非取常数；(ii) 全仓模式不能用此式，需按账户级保证金回放；(iii) 强平价只是触发线，穿仓与部分强平按交易所规则处理。
**本实现**：cross 按账户权益判定，价格跳空可亏穿保证金，权益落到 0 并记录
`liquidation_shortfall`/`bankrupt`；isolated 的亏损以保证金为限；bar 内只有收盘 mark 时，
intrabar 强平路径不可复原，报告标 `liquidation_unverified`。

注意：真实期货账户还需区分余额、已实现/未实现盈亏、可用保证金、账户权益和用于强平判定的保证金余额，不能仅凭这一行近似公式判断强平。

## E. 路径风险与最终完整问题

在路径不确定性分布集合 `Pset` 和合法可执行仓位策略集 `A` 下：

```text
maximize_{policy in A} inf_{P in Pset} E_P[ ln(E_T(policy)/E_0) ]
subject to P( MDD_T(policy) > d_max ) <= alpha  # 明确概率测度或施加 worst-case 版本
```

工程实现采用“单笔 DRK 求解 -> 同一风险门控 -> 执行回放 -> 训练/验证校准 gamma -> 独立测试”，不是声称已经有包含离散撮合和回撤约束的闭式解。路径超限频率是估计值，不是未来真实市场的保证。

三点必须声明，否则上式会被误读为已解决的问题：

- **时间不一致**：MDD 依赖历史峰值 `H_t`，求解必须把 `H_t` 并入状态；不含峰值的策略在路径上是时间不一致的，不能用静态规划近似后声称最优。
- **风险度量不统一**：`inf_P E_P[ln]` 是期望型（最坏情形）目标，而 `P(MDD>d_max) <= alpha` 是概率型约束，两者不是同一套风险度量；若要自洽，应统一为 worst-case 版本（对所有 `P in Pset` 都满足）或统一为概率版本，并在方案中写明选了哪个。
- **可行性可能退化**：`delta` 较大时最坏情形下 `h=0` 往往成为唯一可行解，此时约束全部满足但研究问题已无信息量，必须如实报告而非隐藏。

因此 §E 只作为**目标表述**，工程实现是启发式流程，不得声称达到该问题的最优解。
