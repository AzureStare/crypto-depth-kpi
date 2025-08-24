# Crypto Depth KPI（中文）

用于生成“单个做市商在单个主流交易所”的做市深度建议值（KPI）。输出 CSV/JSON，给出“USDT范围与和Token数量范围”的建议值，并保留必要中间列便于审计与落地。

## 逻辑概览
1) 历史驱动（核心口径）
- 从 CMC 历史行情拉取 `usd_market_depth_2_percent` 序列，计算：
  - 历史平均深度 Average
  - 历史深度标准差 Std
- 静态美元区间：
  - Static_Low = Average − k × Std
  - Static_High = Average + k × Std（默认 k=0.5，可调整）

2) 风险调节（价格波动）
- 动态系数：`factor = 1 - (σ_input - σ_base) × k_dampen`，限幅 `[0.25, 2.0]`
- Dynamic USDT Range = static range × factor
- Dynamic Amount Range = Dynamic USDT Range ÷ `price_usd`

3) 数据兜底（可选）
- 若历史深度缺失，可“启用 CoinGecko 兜底”：从 `tickers?depth=true` 汇总 USDT 现货 ±2% 名义深度，作为该币的“单点静态区间（v,v）”。
- 兜底含义：只在历史为空时介入；若历史与 CG 同时可用，当前版本优先历史，不做混合。

4) 统一列名
- 全链路使用 `*_usd` 与 `*_units` 后缀，避免导出时再改名。

## 环境准备
```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# .env：
# CMC_API_KEY=你的CMCKey（必填）
# COINGECKO_API_KEY=你的CGProKey（可选，用于深度兜底）
```

## 运行示例
- 历史深度 + 波动率（推荐）
```bash
python src/main.py \
  --use_cmc_history --hist_days 7 --hist_interval daily \
  --volatility 0.02
```

- 启用 CoinGecko 兜底（USDT/绿标/白名单）
```bash
python src/main.py \
  --use_cmc_history --hist_days 3 --hist_interval daily \
  --hist_cache_dir .cache/cmc_history --hist_cache_ttl $((6*3600)) \
  --hist_batch_size 25 --hist_batch_sleep 1.0 \
  --use_cg --cg_quote USDT --cg_trust_green \
  --cg_whitelist Binance,OKX,Bybit --cg_method sum \
  --max_cg_assets 40 --cg_request_interval 1.2 \
  --volatility 0.02
```

- 仅使用 CoinGecko 兜底（无历史）
```bash
python src/main.py \
  --use_cg --cg_quote USDT --cg_trust_green \
  --cg_whitelist Binance,OKX,Bybit \
  --cg_method sum \
  --max_cg_assets 40 --cg_request_interval 0.5 \
  --volatility 0.02
```

## 输出列（节选）
- rank, name, symbol, tags
- market_cap_usd, volume_24h_usd, price_usd
- Suggested_Depth_Range_USD
- Static_Depth_USD_Low / Static_Depth_USD_High
- Volatility_Input / Adjustment_Factor
- Dynamic_Suggested_Depth_USD_Low / Dynamic_Suggested_Depth_USD_High
- Dynamic_Suggested_Depth_Units_Low / Dynamic_Suggested_Depth_Units_High
- Suggested_Depth_Range_Units（数量区间字符串）

## 参数说明（CLI）

| 参数 | 类型/默认 | 是否必填 | 说明 |
|---|---|---|---|
| --use_cmc_history | flag | 否 | 启用 CMC 历史深度拉取与均值/标准差计算（核心口径）。 |
| --hist_days | int/7 | 否 | 历史窗口天数（如 7/14/30）。 |
| --hist_interval | str/daily | 否 | 采样间隔（如 daily）。 |
| --use_cg | flag | 否 | 启用 CoinGecko 深度兜底；仅在历史缺失时使用。 |
| --cg_quote | str/USDT | 否 | 计价过滤（逗号分隔），仅聚合这些计价对。 |
| --cg_trust_green | flag | 否 | 仅纳入 trust_score=green 的交易对。 |
| --cg_whitelist | str/空 | 否 | 交易所白名单（逗号分隔），为空表示不限制。 |
| --cg_method | str/sum | 否 | 深度聚合：sum（保守覆盖广）或 median（稳健）。 |
| --max_cg_assets | int/60 | 否 | 最多请求的资产数（避免频率过高）。 |
| --cg_request_interval | float/0.0 | 否 | CG 请求之间的最小间隔秒数（节流）。 |
| --volatility | float/0.02 | 否 | 价格日波动率 σ_input（如 0.02=2%），用于动态调节。 |
| --baseline | float/0.03 | 否 | 波动率基准 σ_base。 |
| --dampen | float/4.0 | 否 | 调节敏感度 k_dampen。 |

环境变量：
- CMC_API_KEY（必填）：CMC Pro API Key。
- COINGECKO_API_KEY（可选）：CoinGecko Pro API Key（启用 --use_cg 时建议配置）。

