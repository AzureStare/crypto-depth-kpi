import time
import logging
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime, timedelta, timezone
import json
import os

import requests
import pandas as pd

CMC_LISTINGS_URL = 'https://pro-api.coinmarketcap.com/v1/cryptocurrency/listings/latest'
CMC_QUOTES_HIST_URL = 'https://pro-api.coinmarketcap.com/v1/cryptocurrency/quotes/historical'

def _build_session() -> requests.Session:
    session = requests.Session()
    adapter = requests.adapters.HTTPAdapter(max_retries=0)
    session.mount('https://', adapter)
    return session

def fetch_token_data(api_key: str, limit: int = 200) -> pd.DataFrame:
    """
    获取前 `limit` 个代币的核心数据并返回为 DataFrame。

    返回字段包含：
    - rank: CMC 排名（cmc_rank）
    - name: 代币名称
    - symbol: 代币符号
    - tags: 标签列表（用于类别权重）
    - price_usd: 最新美元价格（用于将美元深度转换为代币数量）
    - market_cap_usd: 美元市值
    - volume_24h_usd: 24 小时美元成交量

    """
    assert isinstance(api_key, str) and len(api_key) > 0, 'API key must be provided'
    assert isinstance(limit, int) and 1 <= limit <= 5000, 'limit out of range'

    headers = { 'X-CMC_PRO_API_KEY': api_key }
    params = { 'limit': limit, 'convert': 'USD' }

    session = _build_session()
    backoff_seconds = 1.0

    for attempt in range(3):
        try:
            resp = session.get(CMC_LISTINGS_URL, headers=headers, params=params, timeout=15)
            if resp.status_code == 429 or 500 <= resp.status_code < 600:
                raise requests.HTTPError(f'HTTP {resp.status_code}')
            resp.raise_for_status()
            data = resp.json()
            records: List[Dict[str, Any]] = []
            for item in data.get('data', []):
                quote = item.get('quote', {}).get('USD', {}) or {}
                records.append({
                    'rank': item.get('cmc_rank'),
                    'name': item.get('name'),
                    'symbol': item.get('symbol'),
                    'tags': item.get('tags') or [],
                    'price_usd': quote.get('price'),
                    'market_cap_usd': quote.get('market_cap'),
                    'volume_24h_usd': quote.get('volume_24h'),
                })
            df = pd.DataFrame.from_records(records)
            if df.empty:
                logging.warning('No records returned from API')
            return df
        except (requests.RequestException, ValueError) as exc:
            logging.warning('Attempt %s failed: %s', attempt + 1, exc)
            if attempt == 2:
                logging.error('Failed to fetch data after retries')
                raise
            time.sleep(backoff_seconds)
            backoff_seconds *= 2

    return pd.DataFrame()


# ========================= 历史深度（均值/标准差） ========================= #

def _iso8601(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat()


def fetch_depth_series_for_symbol(
    api_key: str,
    symbol: str,
    days: int = 7,
    *,
    interval: str = 'daily',
    time_end: Optional[datetime] = None,
    timeout: int = 20,
    cache_dir: Optional[str] = None,
    cache_ttl_seconds: int = 6 * 3600,
) -> List[float]:
    assert isinstance(api_key, str) and api_key
    assert isinstance(symbol, str) and symbol
    assert isinstance(days, int) and days > 0

    end = time_end or datetime.now(timezone.utc)
    start = end - timedelta(days=days)

    headers = { 'X-CMC_PRO_API_KEY': api_key }
    params = {
        'symbol': symbol,
        'time_start': _iso8601(start),
        'time_end': _iso8601(end),
        'interval': interval,
    }
    # cache key
    cache_key = None
    if cache_dir:
        os.makedirs(cache_dir, exist_ok=True)
        cache_key = os.path.join(
            cache_dir,
            f"hist_{symbol.upper()}_{interval}_{days}_{end.strftime('%Y%m%d%H%M')}.json",
        )
        if os.path.exists(cache_key):
            try:
                if (time.time() - os.path.getmtime(cache_key)) <= cache_ttl_seconds:
                    with open(cache_key, 'r') as f:
                        payload = json.load(f)
                        return payload.get('series', []) or []
            except Exception:
                pass

    session = _build_session()

    backoff = 0.5
    for attempt in range(3):
        try:
            resp = session.get(CMC_QUOTES_HIST_URL, headers=headers, params=params, timeout=timeout)
            if resp.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError(f'HTTP {resp.status_code}')
            resp.raise_for_status()
            data = resp.json() or {}
            quotes = (data.get('data') or {}).get('quotes') or []
            out: List[float] = []
            for q in quotes:
                usd = (q.get('quote') or {}).get('USD') or {}
                depth = usd.get('usd_market_depth_2_percent')
                try:
                    if depth is not None:
                        v = float(depth)
                        if v > 0:
                            out.append(v)
                except (TypeError, ValueError):
                    continue
            # write cache
            if cache_key:
                try:
                    with open(cache_key, 'w') as f:
                        json.dump({'series': out}, f)
                except Exception:
                    pass
            return out
        except (requests.RequestException, ValueError) as exc:
            logging.warning('CMC history fetch failed (%s) for %s: %s', attempt + 1, symbol, exc)
            if attempt == 2:
                raise
            time.sleep(backoff)
            backoff *= 2

    return []


def compute_mean_std(values: List[float]) -> Tuple[Optional[float], Optional[float]]:
    if not values:
        return None, None
    n = len(values)
    mean_v = sum(values) / n
    if n == 1:
        return mean_v, 0.0
    var = sum((x - mean_v) ** 2 for x in values) / (n - 1)
    std_v = var ** 0.5
    return mean_v, std_v


def bulk_fetch_and_compute(
    api_key: str,
    symbols: List[str],
    days: int = 7,
    *,
    interval: str = 'daily',
    request_interval: float = 0.2,
    max_assets: Optional[int] = None,
    cache_dir: Optional[str] = None,
    cache_ttl_seconds: int = 6 * 3600,
    batch_size: int = 25,
    batch_sleep: float = 1.0,
) -> Dict[str, Dict[str, Optional[float]]]:
    out: Dict[str, Dict[str, Optional[float]]] = {}
    count = 0
    for idx, sym in enumerate(symbols):
        if max_assets is not None and count >= max_assets:
            break
        try:
            series = fetch_depth_series_for_symbol(
                api_key, sym, days=days, interval=interval,
                cache_dir=cache_dir, cache_ttl_seconds=cache_ttl_seconds,
            )
            mean_v, std_v = compute_mean_std(series)
            out[sym.upper()] = {'avg': mean_v, 'std': std_v}
        except Exception as exc:
            logging.warning('CMC history compute failed for %s: %s', sym, exc)
        count += 1
        if request_interval and request_interval > 0:
            time.sleep(request_interval)
        # batch sleep
        if batch_size and (idx + 1) % batch_size == 0 and batch_sleep and batch_sleep > 0:
            time.sleep(batch_sleep)
    return out
