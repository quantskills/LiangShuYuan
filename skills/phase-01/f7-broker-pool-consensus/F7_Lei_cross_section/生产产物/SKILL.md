---
name: alpha-F7-production
description: Read the production Parquet output for the F7 cross-sectional futures broker-consensus factor.
tags: [quant, alpha, production, future, cross-section]
---

# F7 Cross-Sectional Production Result

## Purpose
Use this skill when a trading or research agent needs to consume the finalized F7 cross-sectional factor output. This production folder contains the generated factor table and should be read directly during invocation.

## Result File
- Path: `数据库.parquet`
- Format: Parquet
- Primary key: `trade_date + symbol + factor_id`
- Factor ID: `F7`

## Factor Meaning
F7 is a scientific broker-pool consensus-follow factor for Chinese futures. It uses selected core brokers for each underlying, converts long and short open-interest changes into a unified directional change, measures the majority direction and breadth, and produces a signed cross-sectional factor value.

## Fields
| Field | Meaning |
|---|---|
| `trade_date` | Trading date in `YYYYMMDD` form. |
| `asset_type` | Asset class, expected to be `future`. |
| `symbol` | Daily dominant futures contract. |
| `underlying` | Futures underlying/product code. |
| `exchange` | Exchange code. |
| `factor_id` | `F7`. |
| `factor_name` | Human-readable factor name. |
| `factor_value` | Signed broker-consensus value, usually between -1 and 1. |
| `consensus_ratio` | Open-interest-weighted majority share among directional core brokers. |
| `consensus_direction` | `1` bullish, `-1` bearish, `0` neutral or unavailable. |
| `active_core_brokers` | Number of selected brokers with non-zero directional signals. |
| `bullish_core_brokers` | Number of directional core brokers pointing bullish. |
| `bearish_core_brokers` | Number of directional core brokers pointing bearish. |
| `core_broker_list` | Brokers contributing to the day/product signal. |
| `selected_broker_count` | Number of brokers selected for the underlying. |
| `broker_selection_method` | Method used to select the broker pool. |
| `score` | 0-100 score transformed from `factor_value`. |
| `rank` | Daily cross-sectional rank by `factor_value`, descending. |
| `signal` | `1` long, `0` hold, `-1` short after applying the consensus threshold. |
| `consensus_threshold` | Threshold used to activate `signal`, default `0.60`. |
| `core_brokers` | Broker-pool label. |
| `data_version` | Data-generation version string. |
| `update_time` | Timestamp when the artifact was generated. |

## Usage Notes
Trading agents should read `数据库.parquet` directly and must not recalculate the factor during invocation. Use the development artifact folder only when rebuilding, validating, or backtesting the factor.

