# NVIDIA 示例：中国反垄断调查的高优先级筛查

> 固定研究截面：`as_of_date: 2025-11-20`。本文件是历史时间截面示例，不代表当前状态，也不是法律或投资建议。

## 用户问题

NVIDIA 在中国的反垄断事项是否构成投资者应优先跟踪的监管事件？

## 实体与范围

- 法定实体：NVIDIA Corporation
- 证券：NVDA / Nasdaq
- 期间：2024-11-21 至 2025-11-20，首尾日期均包含
- 辖区：中国内地；公司披露在美国 SEC 文件中交叉核对

## 已验证事实与分析边界

中国国家市场监督管理总局于 2024-12-09 公告对英伟达公司涉嫌违反反垄断法及收购迈络思科技附加限制性条件公告开展立案调查。NVIDIA 后续在 SEC 季度报告中披露，中国监管机关已向公司告知初步调查结论，并说明可能的财务与经营限制场景。

监管公告确认“立案调查”；公司文件确认“公司作出了相关披露”。只有监管机关自身文件或其他 Tier 1/2 独立记录才能单独确认监管结论和最终结果。

## 来源

| ID | Tier | 来源 | 用途 |
|---|---:|---|---|
| `source-samr-nvidia` | 1 | [国家市场监督管理总局立案调查公告（2024-12-09）](https://www.samr.gov.cn/xw/zj/art/2024/art_ed4d3090401741a0894e475d35db652b.html) | 确认调查主体、事项与启动状态 |
| `source-sec-nvidia-10q` | 1 | [NVIDIA SEC Form 10-Q，期间截至 2025-10-26](https://www.sec.gov/Archives/edgar/data/1045810/000104581025000230/nvda-20251026.htm) | 确认公司披露内容及公司描述的潜在影响 |

## 示例评分

缺少足以与财务基准比较的可靠下行情景，因此财务因子未知；已知权重正好为 70%，只能生成暂定分。

```json
{
  "status": "provisional",
  "score": 7.1,
  "severity": "HIGH",
  "coverage_percent": 70.0,
  "factors": {
    "financial_exposure": {"score": null, "reason": "No reliable quantified downside and comparable financial base are established."},
    "regulatory_impact": {"score": 8, "reason": "A formal antitrust matter includes disclosed scenarios involving significant remedies or business restrictions."},
    "operational_dependency": {"score": 8, "reason": "Potential restrictions concern access to an important national market and product operations."},
    "reputation_impact": {"score": 4, "reason": "Official antitrust scrutiny creates sustained industry and regional attention."},
    "investor_attention": {"score": 8, "reason": "The issuer repeatedly disclosed the matter and its potential business consequences."}
  }
}
```

## 催化剂与监控清单

- 市监总局发布行政处罚、附加整改、和解或结案文件。
- NVIDIA 后续 SEC 文件更新损失估计、准备金、产品限制或市场准入影响。
- 任何来源冲突均按来源、发布日期和事实字段并列，不擅自选择更严重版本。

