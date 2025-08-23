import pandas as pd

from src.utils.weights import assign_category_weight, DEFAULT_WEIGHT
from src.utils.mapping import map_depth, map_tier, map_depth_for_dataframe


def test_assign_category_weight_no_tags():
    assert assign_category_weight([]) == DEFAULT_WEIGHT


def test_assign_category_weight_unknown_tags():
    assert assign_category_weight(["unknown"]) == DEFAULT_WEIGHT


def test_assign_category_weight_multiple_known_tags_defaults():
    assert assign_category_weight(["stablecoin", "defi"]) == 0.95


def test_assign_category_weight_single_known_tag():
    assert assign_category_weight(["stablecoin"]) == 1.2


def test_assign_category_weight_meme_and_l1_min_rule():
    # memes(0.7) 与 layer-1(1.0) → 取 0.7
    assert assign_category_weight(["memes", "layer-1"]) == 0.7


def test_assign_category_weight_algorithmic_stablecoin_lower_than_asset_backed():
    # algorithmic-stablecoin(0.85)
    assert assign_category_weight(["algorithmic-stablecoin"]) == 0.85


def test_map_depth_and_tier_boundaries():
    # C tier
    assert map_tier(50) == "C"
    assert map_depth(50) == "$40,000-$80,000"
    # B tier lower and upper bounds
    assert map_tier(100) == "B"
    assert map_tier(149.9) == "B"
    # A tier lower and upper bounds
    assert map_tier(150) == "A"
    assert map_tier(179.9) == "A"
    # S tier
    assert map_tier(180) == "S"
    assert map_depth(180) == "$2,000,000-$5,000,000"


def test_dynamic_adjustment_columns_present():
    df = pd.DataFrame([
        {"rank": 1, "name": "X", "symbol": "X", "tags": [], "market_cap": 1, "volume_24h": 1_000_000, "price": 10.0, "final_liquidity_score": 180},
        {"rank": 100, "name": "Y", "symbol": "Y", "tags": [], "market_cap": 1, "volume_24h": 100_000, "price": 1.0, "final_liquidity_score": 120},
    ])
    out = map_depth_for_dataframe(df, volatility_input=0.08, baseline_volatility=0.03, dampening_factor=4.0)
    for col in [
        'Static_Depth_USD_Low','Static_Depth_USD_High',
        'Dynamic_Suggested_Depth_USD_Low','Dynamic_Suggested_Depth_USD_High',
        'Dynamic_Suggested_Depth_Units_Low','Dynamic_Suggested_Depth_Units_High',
        'Suggested_Depth_Range_Units','Volatility_Input','Adjustment_Factor']:
        assert col in out.columns


