# Peter Lynch PEG 成长股评分公式

## PEG

```text
peg = PandaAI data curr_peg_ttm / curr_peg / curr_peg_issue_ttm
```

当接口 PEG 缺失时：

```text
peg = pe_ttm / profit_growth_pct
```

其中 `profit_growth_pct` 使用百分数口径，例如净利润增长 25% 时填 `25`，不是 `0.25`。

## 成长率

优先使用 `get_fina_reports` 返回的同比字段：

```text
profit_growth_pct = ne_t_minority_ty_yoy 或 np_parent_minority_pany_yoy
```

若同比字段缺失，则用最新季度与上一年同季度计算：

```text
profit_growth_pct =
  (latest_net_profit / same_quarter_last_year_net_profit - 1) * 100
```

上一年同季度利润基数必须为正。基数为 0 或负数时，不计算增长率，避免把扭亏样本误判为低 PEG。

## 分析师一致性

```text
recommendations_num =
  strong_buy_num + buy_num + hold + sell_num + strong_sell_num + no_opinion_num

buy_ratio = (strong_buy_num + buy_num) / recommendations_num

analyst_score =
  (2 * strong_buy_num + buy_num - sell_num - 2 * strong_sell_num)
  / (2 * recommendations_num)
```

`analyst_score` 被限制在 `[-1, 1]`。

## 评分

总分 100：

| 子项 | 满分 | 说明 |
|---|---:|---|
| PEG | 35 | PEG 越低越高分，`<= 1` 为核心候选。 |
| 成长率 | 25 | 15%-30% 为偏好的可持续成长区间，30%-50% 降权。 |
| 估值 | 10 | PE 为正且不过高才给分。 |
| 财务质量 | 20 | 净利润为正、经营现金流覆盖净利润、收入增长、现金占市值、P/FCF。 |
| 分析师一致性 | 10 | 覆盖数量、买入比例、强买/卖出结构。 |

## 信号

```text
buy 当且仅当：
  peg <= buy_peg_max
  min_growth_pct <= profit_growth_pct <= max_growth_pct
  0 < pe_ttm <= max_pe
  latest_net_profit > 0
  recommendations_num >= min_recommendations
  buy_ratio >= min_buy_ratio
  lynch_score >= buy_score_min

watch 当：
  PEG 和增长率有效
  peg <= watch_peg_max
  lynch_score >= watch_score_min

否则 avoid
```

默认参数：

```text
min_growth_pct = 15
preferred_growth_ceiling_pct = 30
max_growth_pct = 50
buy_peg_max = 1.0
watch_peg_max = 1.5
max_pe = 45
min_recommendations = 3
min_buy_ratio = 0.50
buy_score_min = 70
watch_score_min = 50
```
