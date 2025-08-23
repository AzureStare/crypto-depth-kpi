from typing import List
import logging

# 基于 CoinMarketCap 的常见 tag 进行权重划分：
# - 说明：此表参考 CMC 的标签语义与赛道风险特征，并结合流动性可预期性做加/降权。
# - 注意：项目可带多个 tag。为稳健起见，当匹配到多个已知 tag 时，采用“保守整合”：取最小权重,也可以自己定义规则，取最大权重，或者取平均权重。权重值自己根据经验调整
TAG_WEIGHTS = {
    # 稳定币
    'stablecoin': 1.2,
    'asset-backed-stablecoin': 1.2,  # 以法币/资产抵押的稳定币
    'algorithmic-stablecoin': 0.85,  # 算法稳定币相对风险更高

    # 基础设施
    'layer-1': 1.0,
    'layer-2': 1.0,
    'interoperability': 0.98,
    'zero-knowledge': 0.98,

    # DeFi / 交易基础设施
    'defi': 0.95,
    'dex': 0.95,
    'derivatives': 0.95,
    'oracle': 0.95,
    'bridge': 0.9,
    'staking': 1.0,

    # 叙事类
    'gaming': 0.9,
    'metaverse': 0.9,
    'nft': 0.9,
    'ai-big-data': 0.95,

    # 其他常见
    'privacy': 0.9,
    'dao': 0.95,
    'wrapped-tokens': 0.95,

    # CMC 上常见的“memes”标签”
    'memes': 0.7,
    'meme': 0.7,

    # RWA
    'real-world-assets': 1.05,
    'rwa': 1.05,
}

DEFAULT_WEIGHT = 0.8  # 默认权重（当无匹配时使用）

def assign_category_weight(tags: List[str]) -> float:
    """
    根据 CMC tags 返回类别权重。

    规则：
    - 非列表或空列表：返回 DEFAULT_WEIGHT。
    - 若匹配到多个已知标签：采取保守策略，返回其中的最小权重（更严格）。
    - 若仅匹配到一个已知标签：返回该标签对应的权重。
    - 若没有匹配到任何已知标签：返回 DEFAULT_WEIGHT。
    """
    if not isinstance(tags, list):
        logging.warning("Tags not a list; using default category weight %s", DEFAULT_WEIGHT)
        return DEFAULT_WEIGHT

    normalized_tags = [str(t).strip().lower() for t in tags if isinstance(t, str)]
    matched_weights = [TAG_WEIGHTS[t] for t in normalized_tags if t in TAG_WEIGHTS]

    if not matched_weights:
        logging.info("No known tags matched; using default category weight %s", DEFAULT_WEIGHT)
        return DEFAULT_WEIGHT

    # 多标签时采用最保守的权重（最小值）
    return min(matched_weights)

# 基于 CoinGecko ±2% 名义美元深度的权重映射（避免魔法数，集中定义）：
# 与 USD 深度分层相协调，给出乘法权重，用于与 Base_Score/Category_Weight 叠乘。
CG_DEPTH_USD_WEIGHT_BRACKETS = [
    # (low, high, weight)
    (150000.0, float('inf'), 1.20),  # S 档
    (75000.0, 149999.9999, 1.10),    # A 档
    (40000.0, 74999.9999, 1.00),     # B 档
    (20000.0, 39999.9999, 0.90),     # C 档
    (0.0, 19999.9999, 0.80),         # 低于 C 档
]

def compute_cg_depth_weight(depth_usd: float | None) -> float:
    """
    将 ±2% 名义美元深度映射为一个乘法权重，用于叠加到最终得分。

    约束：
    - 无效/缺失时返回 1.0（中性，不影响得分）。
    - 阶梯分段见 CG_DEPTH_USD_WEIGHT_BRACKETS。
    """
    try:
        d = float(depth_usd)
    except (TypeError, ValueError):
        return 1.0
    if d <= 0:
        return 1.0
    for low, high, w in CG_DEPTH_USD_WEIGHT_BRACKETS:
        if low <= d <= high:
            return w
    return 1.0
