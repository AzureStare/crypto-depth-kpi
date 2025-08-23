from __future__ import annotations

"""
占位模块：CoinGecko 深度数据获取与聚合。

目标：
- 提供从 CoinGecko /coins/{id}/tickers?depth=true 拉取数据的函数（后续实现）。
- 提供聚合为单一 "±2% 名义美元深度" 数值的函数，供 map_depth_for_dataframe 使用。

当前仅提供函数签名与文档，不做网络请求实现，便于后续接入。
"""

from typing import Dict, Any, List, Optional
import time
import logging
import statistics
import requests
from urllib3.util.retry import Retry

CG_FREE_BASE_URL = 'https://api.coingecko.com/api/v3'
CG_PRO_BASE_URL = 'https://pro-api.coingecko.com/api/v3'

_SESSIONS: Dict[str, requests.Session] = {}

def _build_session(base_url: str) -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=3,
        connect=3,
        read=3,
        backoff_factor=0.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
        raise_on_status=False,
    )
    adapter = requests.adapters.HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=10)
    session.mount('https://', adapter)
    session.headers.update({'Accept': 'application/json'})
    # avoid lingering connections on SIGINT
    session.trust_env = True
    _SESSIONS[base_url] = session
    return session

def _get_session(base_url: str) -> requests.Session:
    existing = _SESSIONS.get(base_url)
    return existing if existing is not None else _build_session(base_url)


def fetch_coin_tickers_with_depth(coin_gecko_coin_id: str, api_key: Optional[str] = None) -> Dict[str, Any]:
    """
    占位：获取单个币种的 tickers（含 depth=true）。

    预期：
    GET /api/v3/coins/{id}/tickers?depth=true
    返回 JSON（包含每个交易对的 cost_to_move_up / cost_to_move_down 字段）。
    """
    assert isinstance(coin_gecko_coin_id, str) and len(coin_gecko_coin_id) > 0
    base = CG_PRO_BASE_URL if (isinstance(api_key, str) and api_key) else CG_FREE_BASE_URL
    url = f"{base}/coins/{coin_gecko_coin_id}/tickers"
    params = { 'depth': 'true', 'include_exchange_logo': 'false' }
    headers = { 'x-cg-pro-api-key': api_key } if api_key else None
    session = _get_session(base)
    backoff = 0.5
    for attempt in range(3):
        try:
            resp = session.get(url, params=params, headers=headers, timeout=20)
            if resp.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError(f"HTTP {resp.status_code}")
            resp.raise_for_status()
            return resp.json()
        except (requests.RequestException, ValueError) as exc:
            logging.warning('CG tickers fetch failed (%s) for %s: %s', attempt + 1, coin_gecko_coin_id, exc)
            if attempt == 2:
                raise
            time.sleep(backoff)
            backoff *= 2


def aggregate_two_percent_depth_usd(
    tickers_payload: Dict[str, Any],
    *,
    method: str = 'sum',
    exchanges_whitelist: Optional[List[str]] = None,
    quote_whitelist: Optional[List[str]] = None,
    require_trust_green: bool = False,
) -> float:
    """
    将 tickers 响应聚合为单一的 ±2% 名义美元深度数值。

    参数：
    - method: 'sum'（保守/更全面）或 'median'（较稳健）等；后续可扩展
    - exchanges_whitelist: 可选，仅纳入白名单交易所（降低噪声）
    """
    if not isinstance(tickers_payload, dict):
        return 0.0
    tickers = tickers_payload.get('tickers') or []
    if not isinstance(tickers, list):
        return 0.0

    depths: List[float] = []
    for t in tickers:
        try:
            if exchanges_whitelist:
                market = (t.get('market') or {}).get('name') or ''
                if market not in exchanges_whitelist:
                    continue
            if quote_whitelist:
                target = (t.get('target') or '').upper()
                allowed = {q.upper() for q in quote_whitelist}
                if target not in allowed:
                    continue
            # 过滤异常/陈旧与低信任
            if t.get('is_anomaly') is True or t.get('is_stale') is True:
                continue
            if require_trust_green and (t.get('trust_score') or '').lower() != 'green':
                continue
            up = t.get('cost_to_move_up_usd')      
            down = t.get('cost_to_move_down_usd')
            
            if up is None or down is None:
                continue
            up_v = float(up)
            down_v = float(down)
            if up_v <= 0 or down_v <= 0:
                continue
            depths.append(min(up_v, down_v))
        except (TypeError, ValueError):
            continue

    if not depths:
        return 0.0
    if method == 'median':
        return float(statistics.median(depths))
    # 默认汇总
    return float(sum(depths))


def fetch_all_coins_list(api_key: Optional[str] = None) -> List[Dict[str, Any]]:
    base = CG_PRO_BASE_URL if (isinstance(api_key, str) and api_key) else CG_FREE_BASE_URL
    url = f"{base}/coins/list"
    headers = { 'x-cg-pro-api-key': api_key } if api_key else None
    session = _get_session(base)
    backoff = 0.5
    for attempt in range(3):
        try:
            resp = session.get(url, params={'include_platform': 'false'}, headers=headers, timeout=15)
            if resp.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError(f"HTTP {resp.status_code}")
            resp.raise_for_status()
            data = resp.json()
            return data if isinstance(data, list) else []
        except (requests.RequestException, ValueError) as exc:
            logging.warning('CG coins list fetch failed (%s): %s', attempt + 1, exc)
            if attempt == 2:
                raise
            time.sleep(backoff)
            backoff *= 2
    return []


def resolve_coin_ids_by_symbol(symbols: List[str], api_key: Optional[str] = None) -> Dict[str, str]:
    """
    基于 /coins/list 粗略解析 symbol -> coin_id。
    若同符号多个候选，简单取第一个（后续可扩展：结合名称/链等 disambiguation）。
    """
    coins = fetch_all_coins_list(api_key=api_key)
    by_symbol: Dict[str, List[Dict[str, Any]]] = {}
    for c in coins:
        sym = str(c.get('symbol') or '').lower()
        if not sym:
            continue
        by_symbol.setdefault(sym, []).append(c)
    mapping: Dict[str, str] = {}
    for sym in symbols:
        key = str(sym or '').lower()
        candidates = by_symbol.get(key)
        if candidates:
            mapping[sym] = candidates[0].get('id')
    return mapping


