import time
import logging
from typing import Any, Dict, List

import requests
import pandas as pd

# 获取前 N 个代币的最新基础信息
CMC_LISTINGS_URL = 'https://pro-api.coinmarketcap.com/v1/cryptocurrency/listings/latest'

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
    - price: 最新美元价格（用于将美元深度转换为代币数量）
    - market_cap: 美元市值
    - volume_24h: 24 小时美元成交量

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
                    'price': quote.get('price'),
                    'market_cap': quote.get('market_cap'),
                    'volume_24h': quote.get('volume_24h'),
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
