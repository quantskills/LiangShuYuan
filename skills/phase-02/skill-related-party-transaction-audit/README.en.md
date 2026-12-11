# skill-related-party-transaction-audit

Result-type BUILD using **`get_stock_rela_party_trans`**.  
Source `amount` is in **10,000 CNY units (万元)**. Material-contract fallback is removed.

```powershell
cd 开发产物
python scripts/test.py
python scripts/build.py --start 20240101 --end 20250630
python scripts/validate_build.py
```

See `开发产物/references/quality_evidence.md`.
