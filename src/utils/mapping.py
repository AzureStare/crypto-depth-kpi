import math
import pandas as pd



def _format_usd_range(low: float, high: float) -> str:
    try:
        low_v = float(low)
        high_v = float(high)
    except (TypeError, ValueError):
        return '$40,000-$80,000'
    low_v = max(0.0, low_v)
    high_v = max(low_v, high_v)
    return f"${low_v:,.0f}-${high_v:,.0f}"

def map_depth_for_dataframe(
    df: pd.DataFrame,
    volatility_input: float | None = None,
    baseline_volatility: float = 0.03,
    dampening_factor: float = 4.0,
    *,
    # 可选：提供一列包含 CoinGecko ±2% 名义美元深度的数值（聚合后），启用则与评分分层做保守合并
    cg_depth_column: str | None = None,
    combine_mode: str = 'conservative',
    # 可选：直接用历史均值与标准差给出静态区间（步骤一/二/三）
    hist_avg_depth_column: str | None = None,
    hist_std_depth_column: str | None = None,
    hist_k: float = 0.5,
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

    # 输入兼容：若 *_usd 列不存在但存在旧列名，则创建别名列
    if 'market_cap_usd' not in df and 'market_cap' in df:
        df['market_cap_usd'] = df['market_cap']
    if 'volume_24h_usd' not in df and 'volume_24h' in df:
        df['volume_24h_usd'] = df['volume_24h']
    if 'price_usd' not in df and 'price' in df:
        df['price_usd'] = df['price']

    # 初始化标签列（将由历史均值/标准差或 CG 数值生成）
    df['Suggested_Depth_Range_USD'] = ''

    # Compute static USD low/high numeric
    static_lows, static_highs = [], []

    # 判断是否提供历史均值/标准差列（优先推荐）
    has_hist_cols = (
        isinstance(hist_avg_depth_column, str) and hist_avg_depth_column in df.columns and
        isinstance(hist_std_depth_column, str) and hist_std_depth_column in df.columns
    )

    if has_hist_cols:
        avg_series = pd.to_numeric(df[hist_avg_depth_column], errors='coerce')
        std_series = pd.to_numeric(df[hist_std_depth_column], errors='coerce')
        for i, (avg_v, std_v) in enumerate(zip(avg_series, std_series)):
            if pd.notnull(avg_v) and pd.notnull(std_v) and avg_v > 0 and std_v >= 0:
                low = max(0.0, float(avg_v) - float(hist_k) * float(std_v))
                high = max(low, float(avg_v) + float(hist_k) * float(std_v))
                static_lows.append(low)
                static_highs.append(high)
                # 使用历史区间覆盖标签
                df.at[i, 'Suggested_Depth_Range_USD'] = _format_usd_range(low, high)
            else:
                # 若无历史数据但有 CG 深度，则用 CG 值作为单点区间
                v = None
                if isinstance(cg_depth_column, str) and cg_depth_column in df.columns:
                    try:
                        vv = float(df.at[i, cg_depth_column])
                        v = vv if vv > 0 else None
                    except Exception:
                        v = None
                if v is not None:
                    low, high = v, v
                    df.at[i, 'Suggested_Depth_Range_USD'] = _format_usd_range(low, high)
                else:
                    # 最后兜底为 0-0
                    low, high = 0.0, 0.0
                    df.at[i, 'Suggested_Depth_Range_USD'] = _format_usd_range(low, high)
                static_lows.append(low)
                static_highs.append(high)
    else:
        # 无历史数据时，若有 CG 深度则用其作为单点区间；否则兜底 0-0
        if isinstance(cg_depth_column, str) and cg_depth_column in df.columns:
            vals = pd.to_numeric(df[cg_depth_column], errors='coerce')
        else:
            vals = pd.Series([float('nan')]*len(df))
        for i, v in enumerate(vals):
            if pd.notnull(v) and v > 0:
                low, high = float(v), float(v)
            else:
                low, high = 0.0, 0.0
            static_lows.append(low)
            static_highs.append(high)
            df.at[i, 'Suggested_Depth_Range_USD'] = _format_usd_range(low, high)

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
    df['price_usd'] = pd.to_numeric(df.get('price_usd'), errors='coerce')
    df['Dynamic_Suggested_Depth_Units_Low'] = df['Dynamic_Suggested_Depth_USD_Low'] / df['price_usd']
    df['Dynamic_Suggested_Depth_Units_High'] = df['Dynamic_Suggested_Depth_USD_High'] / df['price_usd']

    # 兼容性列：将数量下/上限拼接为一个可读区间字符串
    df['Suggested_Depth_Range_Units'] = df.apply(
        lambda r: f"{r['Dynamic_Suggested_Depth_Units_Low']:.6f}-{r['Dynamic_Suggested_Depth_Units_High']:.6f}" if pd.notnull(r['price_usd']) and r['price_usd'] > 0 else '',
        axis=1,
    )

    cols = [
        'rank','name','symbol','tags','market_cap_usd','volume_24h_usd','price_usd',
        'final_liquidity_score','Suggested_Depth_Range_USD',
        'Static_Depth_USD_Low','Static_Depth_USD_High',
        'Volatility_Input','Adjustment_Factor',
        'Dynamic_Suggested_Depth_USD_Low','Dynamic_Suggested_Depth_USD_High',
        'Dynamic_Suggested_Depth_Units_Low','Dynamic_Suggested_Depth_Units_High',
        'Suggested_Depth_Range_Units',
    ]
    return df[cols]
