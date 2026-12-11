# Data guide

The workflow accepts seven canonical tables: `calendar`, `trade_list`,
`details`, `status_changes`, `memberships`, `raw_bars`, and `adjusted_bars`.
Offline fixtures must provide one CSV for each table. Online access is isolated
behind `PandaDataGateway` and requires explicit credentials.

Price indicators use the adjusted bar table for split-aware price history.
Volume, amount, trade status, and limit fields remain from raw bars so adjusted
prices cannot fabricate liquidity. Membership and eligibility are evaluated as
of the analysis date. The data version currently declared by the rules is
`panda-data-v1`.

See `../config/defaults.yml` and `../references/output.schema.json` for the
versioned thresholds and output contract. A fixture pass is not evidence that
the upstream data is current or complete.
