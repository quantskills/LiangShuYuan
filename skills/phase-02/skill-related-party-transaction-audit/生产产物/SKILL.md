# 生产产物 · 关联交易审计

- 文件：`数据库.parquet` + `sample_dashboard.html`
- 版本：`related-party-transaction-audit-v3`
- 接口：`get_stock_rela_party_trans`
- 金额：`amount_wan`（万元）/ `amount_yuan`（人民币元）
- 主键：`(trade_date, build_id, target_id, result_type)`，`target_id=symbol::tx_uid`
- Agent 优先读 parquet，勿在查询时重复全量拉数
