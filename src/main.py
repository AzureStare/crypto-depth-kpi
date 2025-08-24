#!/usr/bin/env python3
import os
import sys
import logging
import argparse
import time
from dotenv import load_dotenv

from utils.data_fetcher import fetch_token_data, bulk_fetch_and_compute
from utils.scoring import calculate_scores
from utils.mapping import map_depth_for_dataframe
from utils.coingecko import resolve_coin_ids_by_symbol, fetch_coin_tickers_with_depth, aggregate_two_percent_depth_usd

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

def main():
    """
    命令行入口：支持波动率动态调节参数。

    参数含义：
    - --volatility: 输入标准差（例如 0.08 表示 8%），用于动态调节深度。
    - --baseline: 基准波动率（默认 0.03）。
    - --dampen: 敏感度系数 k（默认 4.0）。

    关键公式（在 mapping.py 中实现）：
    调节因子 factor = 1 - (σ_input - σ_base) * k
    最终动态深度 = 静态深度 * factor
    动态数量 = 动态深度 / 代币价格
    """
    parser = argparse.ArgumentParser(description='Crypto MarketMaker Metrics depth estimation')
    parser.add_argument('--volatility', type=float, default=0.02, help='输入标准差 (例如 0.02 表示 2%)')
    parser.add_argument('--baseline', type=float, default=0.03, help='基准波动率 (默认 0.03)')
    parser.add_argument('--dampen', type=float, default=4.0, help='敏感度系数 k (默认 4.0)')
    parser.add_argument('--use_cg', action='store_true', help='启用 CoinGecko 深度聚合并与评分分层保守合并')
    parser.add_argument('--cg_method', type=str, default='sum', choices=['sum','median'], help='CG 深度聚合方法')
    parser.add_argument('--cg_whitelist', type=str, default='', help='逗号分隔的交易所白名单')
    parser.add_argument('--cg_quote', type=str, default='USDT', help='只聚合该计价（逗号分隔，默认 USDT）')
    parser.add_argument('--cg_trust_green', action='store_true', help='仅纳入 trust_score=green 的交易对')
    parser.add_argument('--combine_mode', type=str, default='conservative', choices=['conservative','prefer_cg'], help='分层合并模式')
    parser.add_argument('--max_cg_assets', type=int, default=60, help='最多从前 N 个资产拉取 CG 深度以避免过多请求')
    parser.add_argument('--cg_request_interval', type=float, default=0.0, help='每个 CG 请求之间的最小间隔秒数（限流）')
    parser.add_argument('--stability_csv', type=str, default='', help='可选：包含 symbol,depth_stability_std 的 CSV 路径，用于稳定性分数')
    parser.add_argument('--hist_days', type=int, default=7, help='CMC 历史深度窗口天数')
    parser.add_argument('--hist_interval', type=str, default='daily', help='CMC 历史采样间隔 (daily/hourly ...)')
    parser.add_argument('--use_cmc_history', action='store_true', help='启用 CMC 历史深度均值/标准差计算（内存合并，无需 CSV）')
    parser.add_argument('--hist_cache_dir', type=str, default='.cache/cmc_history', help='CMC 历史深度缓存目录')
    parser.add_argument('--hist_cache_ttl', type=int, default=6*3600, help='缓存有效期（秒）')
    parser.add_argument('--hist_batch_size', type=int, default=25, help='每批处理的资产数量')
    parser.add_argument('--hist_batch_sleep', type=float, default=1.0, help='批次间的休眠秒数')
    args = parser.parse_args()
    load_dotenv()
    api_key = os.getenv('CMC_API_KEY')
    cg_api_key = os.getenv('COINGECKO_API_KEY')
    if not api_key or not cg_api_key:
        missing = []
        if not api_key:
            missing.append('CMC_API_KEY')
        if not cg_api_key:
            missing.append('COINGECKO_API_KEY')
        logging.error('Missing required environment variables: %s', ', '.join(missing))
        sys.exit(1)
    logging.info('Starting depth estimation run')
    df = fetch_token_data(api_key)
    logging.info('Fetched token data: %s rows', getattr(df, 'shape', ('?', '?'))[0])

    # 可选：合并稳定性标准差（由外部任务/脚本预先计算的 7 天 ±2% 深度标准差）
    if args.stability_csv:
        import pandas as pd
        try:
            stab = pd.read_csv(args.stability_csv)
            cols = set(c.lower() for c in stab.columns)
            # 兼容不同列名大小写
            sym_col = 'symbol' if 'symbol' in cols else next((c for c in stab.columns if c.lower()=='symbol'), 'symbol')
            std_col = 'depth_stability_std' if 'depth_stability_std' in cols else next((c for c in stab.columns if c.lower()=='depth_stability_std'), 'depth_stability_std')
            stab = stab.rename(columns={sym_col: 'symbol', std_col: 'depth_stability_std'})[['symbol','depth_stability_std']]
            stab['symbol'] = stab['symbol'].astype(str).str.upper()
            df['symbol'] = df['symbol'].astype(str).str.upper()
            df = df.merge(stab, on='symbol', how='left')
            logging.info('Merged stability CSV: %s rows with std', stab['depth_stability_std'].notnull().sum())
        except Exception as exc:
            logging.warning('Stability CSV merge skipped: %s', exc)

    # 可选：在线拉取 CMC 历史深度并计算均值/标准差，直接内存合并
    if args.use_cmc_history and not df.empty:
        try:
            symbols = [str(s) for s in df['symbol'].dropna().unique().tolist()]
            hist = bulk_fetch_and_compute(
                api_key=api_key,
                symbols=symbols,
                days=args.hist_days,
                interval=args.hist_interval,
                request_interval=0.2,
                max_assets=None,
                cache_dir=args.hist_cache_dir,
                cache_ttl_seconds=args.hist_cache_ttl,
                batch_size=args.hist_batch_size,
                batch_sleep=args.hist_batch_sleep,
            )
            df['symbol'] = df['symbol'].astype(str).str.upper()
            avg_map = {k: v.get('avg') for k, v in hist.items()}
            std_map = {k: v.get('std') for k, v in hist.items()}
            df['avg_depth_hist_usd'] = df['symbol'].map(avg_map)
            df['std_depth_hist_usd'] = df['symbol'].map(std_map)
            logging.info('CMC history merged: avg=%s std=%s non-null',
                         int(df['avg_depth_hist_usd'].notnull().sum()),
                         int(df['std_depth_hist_usd'].notnull().sum()))
        except Exception as exc:
            logging.warning('CMC history step skipped: %s', exc)

    if args.use_cg and not df.empty:
        # 尝试以 symbol 解析 CoinGecko coin_id，并拉取 tickers?depth=true 后聚合
        try:
            symbols = [str(s) for s in df['symbol'].dropna().unique().tolist()]
            sym_to_id = resolve_coin_ids_by_symbol(symbols, api_key=cg_api_key)
            whitelist = [x.strip() for x in args.cg_whitelist.split(',') if x.strip()] or None
            quote_whitelist = [x.strip() for x in args.cg_quote.split(',') if x.strip()] or None
            depths: dict[str, float] = {}
            processed = 0
            for sym, cg_id in sym_to_id.items():
                try:
                    payload = fetch_coin_tickers_with_depth(cg_id, api_key=cg_api_key)
                    depth_val = aggregate_two_percent_depth_usd(
                        payload,
                        method=args.cg_method,
                        exchanges_whitelist=whitelist,
                        quote_whitelist=quote_whitelist,
                        require_trust_green=args.cg_trust_green,
                    )
                    depths[sym.upper()] = depth_val
                except Exception as exc:  
                    logging.warning('CG depth aggregation failed for %s (%s): %s', sym, cg_id, exc)
                processed += 1
                if args.max_cg_assets and processed >= args.max_cg_assets:
                    logging.info('Reached max CG assets limit: %s', args.max_cg_assets)
                    break
                if args.cg_request_interval and args.cg_request_interval > 0:
                    time.sleep(args.cg_request_interval)
            # 写入 DataFrame 列（匹配 symbol）
            df['cg_depth_2pct_usd'] = df['symbol'].apply(lambda s: depths.get(str(s).upper(), float('nan')))
        except Exception as exc:
            logging.warning('CG integration step skipped due to error: %s', exc)

    # 先拿到 CG 深度列，再计算分数（以便纳入 cg_depth_weight）
    df = calculate_scores(df)

    df = map_depth_for_dataframe(
        df,
        volatility_input=args.volatility,
        baseline_volatility=args.baseline,
        dampening_factor=args.dampen,
        cg_depth_column='cg_depth_2pct_usd' if 'cg_depth_2pct_usd' in df.columns else None,
        combine_mode=args.combine_mode,
        hist_avg_depth_column='avg_depth_hist_usd' if 'avg_depth_hist_usd' in df.columns else None,
        hist_std_depth_column='std_depth_hist_usd' if 'std_depth_hist_usd' in df.columns else None,
        hist_k=0.5,
    )
    # 导出前重命名列以标注单位
    df.to_csv('multifactor_depth_suggestions.csv', index=False)
    df.to_json('multifactor_depth_suggestions.json', orient='records', lines=False)
    logging.info('Completed: files saved at ./multifactor_depth_suggestions.csv and ./multifactor_depth_suggestions.json')

if __name__ == '__main__':
    main()
