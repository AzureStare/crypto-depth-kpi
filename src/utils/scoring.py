import pandas as pd

from .weights import assign_category_weight, compute_cg_depth_weight

def calculate_scores(df: pd.DataFrame) -> pd.DataFrame:
    """
    计算各代币的综合流动性得分（final_liquidity_score）。

    公式与步骤：
    1) 市值得分 Market_Cap_Score = 201 - rank
       - 排名越靠前（rank 越小），得分越高。
    2) 成交量排名：按 24h 成交量降序排名得到 volume_rank
       -> 成交量得分 Volume_Score = 201 - volume_rank
    3) 深度稳定性分数（可选）：若存在列 depth_stability_std（历史 ±2% 深度标准差，数值越小越稳）
       - stability_rank = rank(depth_stability_std, ascending=True)
       - Stability_Score = 201 - stability_rank
    4) 基础得分 Base_Score：
       - 若存在稳定性分数：Base = MC*0.4 + VOL*0.3 + STAB*0.3
       - 否则回退旧权重：Base = MC*0.6 + VOL*0.4
    5) 类别权重 Category_Weight：由标签映射得到（见 weights.py）
    6) CG 深度权重 Cg_Depth_Weight：若存在列 `cg_depth_2pct_usd`，按分段映射为乘法权重；否则为 1.0
    7) 最终流动性得分 Final_Liquidity_Score = Base_Score * Category_Weight * Cg_Depth_Weight
    """
    df = df.copy()
    if df.empty:
        return df

    df['rank'] = pd.to_numeric(df['rank'], errors='coerce')
    df['volume_24h_usd'] = pd.to_numeric(df['volume_24h_usd'], errors='coerce')

    # 1) 市值得分
    df['market_cap_score'] = 201 - df['rank']
    df['volume_rank'] = df['volume_24h_usd'].rank(ascending=False, method='min')
    # 2) 成交量得分
    df['volume_score'] = 201 - df['volume_rank']

    # 3) 可选：深度稳定性分数（历史标准差越小越好）
    stability_available = 'depth_stability_std' in df.columns
    if stability_available:
        df['depth_stability_std'] = pd.to_numeric(df['depth_stability_std'], errors='coerce')
        if df['depth_stability_std'].notnull().any():
            # NaN 视为最差（排在末尾）
            df['stability_rank'] = df['depth_stability_std'].rank(ascending=True, method='min', na_option='bottom')
            df['stability_score'] = 201 - df['stability_rank']
        else:
            stability_available = False

    # 4) 基础分数
    if stability_available:
        df['base_score'] = df['market_cap_score'] * 0.4 + df['volume_score'] * 0.3 + df['stability_score'] * 0.3
    else:
        df['base_score'] = df['market_cap_score'] * 0.6 + df['volume_score'] * 0.4

    # 5) 叠加类别权重与 CG 深度权重得到最终得分
    df['category_weight'] = df['tags'].apply(assign_category_weight)
    # CG 深度权重（若列不存在或无效，则为 1.0）
    if 'cg_depth_2pct_usd' in df.columns:
        df['cg_depth_weight'] = df['cg_depth_2pct_usd'].apply(compute_cg_depth_weight)
    else:
        df['cg_depth_weight'] = 1.0
    df['final_liquidity_score'] = df['base_score'] * df['category_weight'] * df['cg_depth_weight']

    return df
