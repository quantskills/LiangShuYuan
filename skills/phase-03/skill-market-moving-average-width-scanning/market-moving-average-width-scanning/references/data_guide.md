# PandaData contract

The adapter uses the installed PandaData SDK without credentials in source code.

## Authentication

Set `PANDA_DATA_USERNAME` and `PANDA_DATA_PASSWORD` in the process environment. The
gateway calls `panda_data.init_token(username=..., password=...)`; missing values
raise `AuthenticationError`. Credential values are never logged.

## SDK calls

The exact calls are:

```python
panda_data.get_trade_cal(start_date="20260101", end_date="20260811", exchange="SH", is_trading_day=1)
panda_data.get_trade_list(date="20260811", exchange="SH")
panda_data.get_stock_daily(symbol=["000001.SZ"], start_date="20260101", end_date="20260811", st=True)
panda_data.get_stock_detail(symbol=["000001.SZ"], status=None)
panda_data.get_index_detail(symbol=None, status=1)
panda_data.get_index_weights(index_symbol=benchmark_symbols["hs300"], start_date="20260101", end_date="20260811")
panda_data.get_index_daily(symbol=list(benchmark_symbols.values()), start_date="20260101", end_date="20260811")
```

Dates are accepted as parseable dates and sent to the SDK as `YYYYMMDD`. Daily
requests are split into inclusive ranges no more than 1,460 calendar days apart,
and symbol lists are sorted and split into batches of 200.

## Stable schemas and aliases

Daily data is returned as `date`, `symbol`, `close`, `trade_status`, and `name`.
The only accepted aliases are `date`/`trade_date`, `symbol`/`stock_symbol`,
`close`, `trade_status`, and `name`/`stock_name`. Dates become ISO `YYYY-MM-DD`
strings; close is numeric with nulls preserved. Missing required fields raise
`DataContractError`, and duplicate `date + symbol` rows are rejected by the
normalizer.

Calendar data is normalized to `date`, `is_trading_day`; index daily data to
`date`, `symbol`, `close`. Detail and weight responses retain their SDK columns
until their downstream contracts are defined.

## Retry policy

At most six attempts are made. Error code `200004` re-authenticates from the
environment and retries; rate-limit codes `500001` and `500010` and timeout/connection/OS
errors use bounded exponential waits capped at 30 seconds. Authentication and
schema errors are not swallowed.
