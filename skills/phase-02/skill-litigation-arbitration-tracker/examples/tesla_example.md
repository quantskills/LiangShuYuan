# Tesla 示例：普通商事仲裁的低优先级筛查

> 固定研究截面：`as_of_date: 2025-04-30`。本文件演示工作流和证据边界，不代表当前案件状态，也不是法律或投资建议。

## 用户问题

分析 Tesla, Inc. 最近 12 个月已验证的诉讼、仲裁和监管事件，判断哪些事项值得投资者持续跟踪。

## 实体与范围

- 法定实体：Tesla, Inc.
- 证券：TSLA / Nasdaq
- 期间：2024-05-01 至 2025-04-30，首尾日期均包含
- 本示例事件：`Tesla Motors, Inc. v. Balan`，美国第九巡回上诉法院，案号 `22-16623`

## 已验证事实

美国第九巡回上诉法院于 2025-04-14 发布意见，撤销地区法院确认仲裁裁决的命令，并指示因缺乏事项管辖权而驳回确认申请。该裁判处理的是联邦法院确认仲裁裁决的管辖权问题；不应从该意见推断 Tesla 的公司级诉讼风险或投资结论。

## 来源

| ID | Tier | 来源 | 用途 |
|---|---:|---|---|
| `source-ca9-balan` | 1 | [美国第九巡回上诉法院意见（2025-04-14）](https://cdn.ca9.uscourts.gov/datastore/opinions/2025/04/14/22-16623.pdf) | 确认案号、裁判日期、程序结果和管辖权理由 |

## 示例评分

`financial_exposure` 保持未知，因为该意见不足以建立可验证的公司下行情景和财务基准。其余因子只对这一案件评分，不代表 Tesla 总体分数。

```json
{
  "status": "provisional",
  "score": 1.3,
  "severity": "LOW",
  "coverage_percent": 70.0,
  "factors": {
    "financial_exposure": {"score": null, "reason": "The opinion does not establish a comparable issuer-level downside amount."},
    "regulatory_impact": {"score": 0, "reason": "This is not a regulatory action."},
    "operational_dependency": {"score": 2, "reason": "The verified ruling concerns a discrete employment-related arbitration confirmation dispute."},
    "reputation_impact": {"score": 2, "reason": "The record supports localized dispute attention, not broad stakeholder harm."},
    "investor_attention": {"score": 2, "reason": "The ruling is a discrete legal catalyst without evidence that it dominated issuer disclosures."}
  }
}
```

## 监控清单

- 仅在后续法院记录显示新的实体性裁判、可量化财务敞口或公司重大披露时重新评分。
- 不因媒体转述、社交媒体讨论或同名当事人自动创建新案件。

