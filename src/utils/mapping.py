import math
import pandas as pd

# 深度区间（美元）对应分层：将最终流动性得分映射到静态名义美元深度
# 校准规则（步骤零→步骤二）：
# - S: score ≥ 180 → $2,000,000-$5,000,000
# - A: 150 ≤ score < 180 → $500,000-$1,000,000
# - B: 100 ≤ score < 150 → $100,000-$250,000
# - C: score < 100 → $40,000-$80,000
DEPTH_BRACKETS = [
    (180, float('inf'), '$2,000,000-$5,000,000', 'S'),
    (150, 179.9999, '$500,000-$1,000,000', 'A'),
    (100, 149.9999, '$100,000-$250,000', 'B'),
    (float('-inf'), 99.9999, '$40,000-$80,000', 'C'),
]

def map_depth(score: float) -> str:
    for low, high, label, _ in DEPTH_BRACKETS:
        if low <= score <= high:
            return label
    return '$20,000-$40,000'

def map_tier(score: float) -> str:
    for low, high, _, tier in DEPTH_BRACKETS:
        if low <= score <= high:
            return tier
    return 'C'

# 使用 ±2% 名义美元深度进行分层时的美元区间（与静态标签保持一致）
USD_DEPTH_BRACKETS = [
    (2000000.0, float('inf'), '$2,000,000-$5,000,000', 'S'),
    (500000.0, 1000000.0, '$500,000-$1,000,000', 'A'),
    (100000.0, 250000.0, '$100,000-$250,000', 'B'),
    (float('-inf'), 100000.0, '$40,000-$80,000', 'C'),
]

def map_usd_depth_label(depth_usd: float) -> str:
    """
    将 CoinGecko ±2% 名义美元深度映射到与静态标签一致的美元区间字符串。
    """
    try:
        d = float(depth_usd)
    except (TypeError, ValueError):
        return '$20,000-$40,000'
    for low, high, label, _ in USD_DEPTH_BRACKETS:
        if low <= d <= high:
            return label
    # 落在间隙时：按临近上档位就近归类
    if 250000.0 < d < 500000.0:
        return '$500,000-$1,000,000'
    if 80000.0 < d < 100000.0:
        return '$100,000-$250,000'
    return '$40,000-$80,000'

def map_usd_depth_tier(depth_usd: float) -> str:
    """
    将 CoinGecko ±2% 名义美元深度映射到等级（S/A/B/C）。
    """
    try:
        d = float(depth_usd)
    except (TypeError, ValueError):
        return 'C'
    for low, high, _, tier in USD_DEPTH_BRACKETS:
        if low <= d <= high:
            return tier
    if 250000.0 < d < 500000.0:
        return 'A'
    if 80000.0 < d < 100000.0:
        return 'B'
    return 'C'

_TIER_ORDER = {'S': 4, 'A': 3, 'B': 2, 'C': 1}

def _pick_conservative_tier(tier_a: str, tier_b: str) -> str:
    """
    取更保守（较差）的一档：S>A>B>C。
    """
    rank_a = _TIER_ORDER.get(str(tier_a), 1)
    rank_b = _TIER_ORDER.get(str(tier_b), 1)
    return tier_a if rank_a <= rank_b else tier_b

def _parse_usd_range_label(label: str) -> tuple:
    """
    将形如 "$75,000-$150,000" 的字符串解析为数值下/上限（单位：美元）。
    """
    parts = label.replace('$', '').split('-')
    low = float(parts[0].replace(',', '').strip())
    high = float(parts[1].replace(',', '').strip())
    return low, high

def map_depth_for_dataframe(
    df: pd.DataFrame,
    volatility_input: float | None = None,
    baseline_volatility: float = 0.03,
    dampening_factor: float = 4.0,
    *,
    # 可选：提供一列包含 CoinGecko ±2% 名义美元深度的数值（聚合后），启用则与评分分层做保守合并
    cg_depth_column: str | None = None,
    combine_mode: str = 'conservative',
) -> pd.DataFrame:
    """
    将最终得分映射为静态/动态美元深度，并转换为代币数量区间。

    关键计算：
    1) 静态区间（美元）：由分层规则直接给出（不依赖价格）
    2) 波动率调节因子（Adjustment_Factor）：
       - 公式：factor = 1 - (σ_input - σ_base) * k
         · σ_input: 输入标准差（如 0.08 表示 8%）
         · σ_base: 基准波动率（默认 0.03）
         · k: 敏感度系数（默认 4.0）
       - 意义：当 σ_input > σ_base → factor < 1，自动下调要求；反之上调。
       - 限幅：为避免极端值，限制在 [0.25, 2.0]
    3) 动态区间（美元）：静态区间 * factor
    4) 动态区间（代币数量）：动态美元区间 / price
    """
    df = df.copy()
    if df.empty:
        return df

    # 基于评分的静态分层与区间（兼容旧行为）
    df['Suggested_Depth_Range_USD'] = df['final_liquidity_score'].apply(map_depth)
    df['Depth_Tier'] = df['final_liquidity_score'].apply(map_tier)

    # 若提供 CoinGecko 深度列，则计算 CG 分层并与评分分层进行合并（默认保守合并）
    if isinstance(cg_depth_column, str) and cg_depth_column in df.columns:
        cg_depth_numeric = pd.to_numeric(df[cg_depth_column], errors='coerce')
        mask_valid = cg_depth_numeric.notnull() & (cg_depth_numeric > 0)

        df['Suggested_Depth_Range_USD_CG'] = ''
        df['Depth_Tier_CG'] = ''
        df.loc[mask_valid, 'Suggested_Depth_Range_USD_CG'] = cg_depth_numeric[mask_valid].apply(map_usd_depth_label)
        df.loc[mask_valid, 'Depth_Tier_CG'] = cg_depth_numeric[mask_valid].apply(map_usd_depth_tier)

        if combine_mode == 'conservative':
            # 仅当该行存在有效 CG 深度时才进行保守合并；否则保留评分分层
            final_tiers: list[str] = []
            final_labels: list[str] = []
            for i in range(len(df)):
                t_score = df.at[i, 'Depth_Tier']
                lbl_score = df.at[i, 'Suggested_Depth_Range_USD']
                t_cg = df.at[i, 'Depth_Tier_CG']
                lbl_cg = df.at[i, 'Suggested_Depth_Range_USD_CG']
                if isinstance(t_cg, str) and t_cg in _TIER_ORDER:
                    t_final = _pick_conservative_tier(t_score, t_cg)
                    final_tiers.append(t_final)
                    final_labels.append(lbl_cg if t_final == t_cg else lbl_score)
                else:
                    final_tiers.append(t_score)
                    final_labels.append(lbl_score)
            df['Depth_Tier'] = final_tiers
            df['Suggested_Depth_Range_USD'] = final_labels
        elif combine_mode == 'prefer_cg':
            # 仅覆盖存在有效 CG 深度的行
            df.loc[mask_valid, 'Depth_Tier'] = df.loc[mask_valid, 'Depth_Tier_CG']
            df.loc[mask_valid, 'Suggested_Depth_Range_USD'] = df.loc[mask_valid, 'Suggested_Depth_Range_USD_CG']

    # Compute static USD low/high numeric
    static_lows, static_highs = [], []
    for label in df['Suggested_Depth_Range_USD']:
        low, high = _parse_usd_range_label(label)
        static_lows.append(low)
        static_highs.append(high)
    df['Static_Depth_USD_Low'] = static_lows
    df['Static_Depth_USD_High'] = static_highs

    # 波动率调节因子：factor = 1 - (σ_input - σ_base) * k
    if volatility_input is None or not isinstance(volatility_input, (int, float)) or math.isnan(volatility_input):
        adjustment_factor = 1.0
    else:
        adjustment_factor = 1.0 - (volatility_input - baseline_volatility) * dampening_factor
        # 限幅避免出现过小/过大（负数或过度放大）
        adjustment_factor = max(0.25, min(2.0, adjustment_factor))

    df['Volatility_Input'] = volatility_input if volatility_input is not None else float('nan')
    df['Adjustment_Factor'] = adjustment_factor

    # 动态美元区间
    df['Dynamic_Suggested_Depth_USD_Low'] = df['Static_Depth_USD_Low'] * adjustment_factor
    df['Dynamic_Suggested_Depth_USD_High'] = df['Static_Depth_USD_High'] * adjustment_factor

    # 动态数量区间：单位 = 美元 / 价格
    df['price'] = pd.to_numeric(df.get('price'), errors='coerce')
    df['Dynamic_Suggested_Depth_Units_Low'] = df['Dynamic_Suggested_Depth_USD_Low'] / df['price']
    df['Dynamic_Suggested_Depth_Units_High'] = df['Dynamic_Suggested_Depth_USD_High'] / df['price']

    # 兼容性列：将数量下/上限拼接为一个可读区间字符串
    df['Suggested_Depth_Range_Units'] = df.apply(
        lambda r: f"{r['Dynamic_Suggested_Depth_Units_Low']:.6f}-{r['Dynamic_Suggested_Depth_Units_High']:.6f}" if pd.notnull(r['price']) and r['price'] > 0 else '',
        axis=1,
    )

    cols = [
        'rank','name','symbol','tags','market_cap','volume_24h','price',
        'final_liquidity_score','Depth_Tier','Suggested_Depth_Range_USD',
        'Static_Depth_USD_Low','Static_Depth_USD_High',
        'Volatility_Input','Adjustment_Factor',
        'Dynamic_Suggested_Depth_USD_Low','Dynamic_Suggested_Depth_USD_High',
        'Dynamic_Suggested_Depth_Units_Low','Dynamic_Suggested_Depth_Units_High',
        'Suggested_Depth_Range_Units',
    ]
    return df[cols]
