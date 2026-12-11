# F7 Harness 验收报告

- 状态：PASS
- 生成时间：2026-06-24 20:28:15
- 通过项：12
- 失败项：0

## 检查结果

| 检查项 | 状态 | 说明 |
|---|---|---|
| 交付目录结构检查 | PASS | 全部必需文件存在 |
| 生产 Parquet 可读取检查 | PASS | 读取成功，行数 3761，字段数 23 |
| 生产字段完整性检查 | PASS | 必需字段完整 |
| 生产主键唯一检查 | PASS | 重复主键数: 0 |
| 生产必需字段非空检查 | PASS | 必需字段空值总数: 0 |
| score 范围检查 | PASS | score 越界或非数值数量: 0 |
| signal 合法性检查 | PASS | 非法 signal 数量: 0 |
| factor_id 检查 | PASS | factor_id: ['F7'] |
| 期货移仓换月口径检查 | PASS | 映射重复数: 0; 未匹配映射数: 0; symbol 与 dominant_contract 不一致数: 0 |
| 开发面板字段检查 | PASS | 开发面板字段完整 |
| 开发面板数据质量检查 | PASS | 重复主键数: 0; 因子缺失数: 0 |
| 验证/回测脚本执行 | PASS | validate.py 和 backtest.py 均执行成功 |
