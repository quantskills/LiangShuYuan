# demo.mp4 录制说明（3–5 分钟）

## 录前准备

```powershell
$env:PANDA_DATA_USERNAME="你的账号"
$env:PANDA_DATA_PASSWORD="你的密码"
cd 作业\skill-related-party-transaction-audit\开发产物
```

## 推荐镜头

1. **0:00–0:40** 说明作业接口名不存在、回退重大合同 `is_related_party_transaction=1`
2. **0:40–1:40** `python scripts/test.py` → 17/17
3. **1:40–3:00** `python scripts/build.py` → 154 条 / high·medium 分布
4. **3:00–4:00** `validate_build.py` + 打开中文看板
5. **4:00–5:00** 打开 `quality_evidence.md`，说明金额优先分级（避免凡关联即 high）

## 输出

保存为：`开发产物/demo.mp4`
