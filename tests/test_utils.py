import pandas as pd

from src.utils.weights import assign_category_weight, DEFAULT_WEIGHT
from src.utils.mapping import map_depth_for_dataframe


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


def test_formula_driven_static_from_history():
    df = pd.DataFrame([
        {"rank": 1, "name": "X", "symbol": "X", "tags": [], "market_cap": 1, "volume_24h": 1_000_000, "price": 10.0, "final_liquidity_score": 180,
         "avg": 3_000_000.0, "std": 100_000.0},
    ])
    out = map_depth_for_dataframe(
        df,
        volatility_input=0.08,
        baseline_volatility=0.03,
        dampening_factor=4.0,
        hist_avg_depth_column='avg',
        hist_std_depth_column='std',
        hist_k=0.5,
    )
    # 静态区间 = 3,000,000 ± 0.5*100,000 → [2,950,000, 3,050,000]
    assert out.iloc[0]['Static_Depth_USD_Low'] == 2_950_000.0
    assert out.iloc[0]['Static_Depth_USD_High'] == 3_050_000.0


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


