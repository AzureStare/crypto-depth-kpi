# Crypto MM Metrics

A Python script that fetches top 200 tokens from CoinMarketCap, computes a multi-factor liquidity score, and outputs CSV/JSON depth suggestions.

## Setup
1. python3 -m venv venv && source venv/bin/activate
2. pip install -r requirements.txt
3. cp .env.example .env and fill the following env vars in .env:
   - CMC_API_KEY=your_cmc_key
   - COINGECKO_API_KEY=your_cg_key  # optional; set if you want CG Pro API

## Run

Basic (CMC only):
```bash
python src/main.py --volatility 0.08
```

With CoinGecko depth (uses COINGECKO_API_KEY from .env if present):
```bash
python src/main.py \
  --use_cg \
  --cg_quote USDT \
  --cg_trust_green \
  --cg_whitelist Binance,OKX,Bybit \
  --cg_method sum \
  --combine_mode conservative \
  --max_cg_assets 40 \
  --cg_request_interval 0.4 \
  --volatility 0.02
```

Notes:
- When `--use_cg` is enabled, the app fetches ±2% depth via CoinGecko tickers API and combines tiers conservatively with the score-based tier.
