# 药企专利示例：Amgen v. Sanofi 的投资重要性筛查

> 固定研究截面：`as_of_date: 2023-08-15`。本文件是历史示例，不代表当前专利组合或诉讼状态，也不是法律或投资建议。

## 用户问题

大型药企核心产品相关专利裁判应如何进入事件驱动投资研究，而不把专利失效直接等同于确定财务损失？

## 实体与范围

- 法定实体：Amgen Inc.
- 证券：AMGN / Nasdaq
- 期间：2022-08-16 至 2023-08-15，首尾日期均包含
- 事件：`Amgen Inc. v. Sanofi`，美国最高法院，案号 `21-757`

## 已验证事实

美国最高法院于 2023-05-18 作出判决，维持涉案专利权利要求因未满足 enablement 要求而无效的结果。Amgen 的 SEC 季度报告随后披露了该裁判及相关专利诉讼背景。

法院意见确认裁判结果和法律理由；公司文件确认 Amgen 作出的业务披露。不得仅凭专利裁判推断确定的销量、市场份额、损失金额或股价因果关系。

## 来源

| ID | Tier | 来源 | 用途 |
|---|---:|---|---|
| `source-scotus-amgen` | 1 | [美国最高法院意见（2023-05-18）](https://www.supremecourt.gov/opinions/22pdf/21-757_k5g1.pdf) | 确认案号、裁判日期、结果与法律理由 |
| `source-sec-amgen-10q` | 1 | [Amgen SEC Form 10-Q，期间截至 2023-06-30](https://www.sec.gov/Archives/edgar/data/318154/000031815423000053/amgn-20230630.htm) | 确认公司披露及产品/专利争议背景 |

## 示例评分

由于没有从上述来源建立可验证的损失区间与可比财务基准，财务因子未知。专利对重要产品竞争保护的关系可支持经营依赖评分，但不等于确定损失。

```json
{
  "status": "provisional",
  "score": 3.3,
  "severity": "MEDIUM",
  "coverage_percent": 70.0,
  "factors": {
    "financial_exposure": {"score": null, "reason": "The sources do not establish a reliable issuer-level loss range relative to a financial base."},
    "regulatory_impact": {"score": 0, "reason": "The verified event is a civil patent judgment, not a regulatory action."},
    "operational_dependency": {"score": 8, "reason": "The judgment affects patent protection associated with an important commercial product area."},
    "reputation_impact": {"score": 2, "reason": "The evidence supports specialized industry attention rather than broad brand harm."},
    "investor_attention": {"score": 4, "reason": "The issuer included the judgment in a formal quarterly filing."}
  }
}
```

## 催化剂与监控清单

- 后续专利申请、不同专利族诉讼或竞争产品批准不得与本案自动归并。
- 只有可验证的产品收入、准备金、竞争进入或新的司法裁判出现后，才更新相应因子。
- 将“专利裁判事实”“对竞争保护的分析”和“财务未知项”分栏呈现。

