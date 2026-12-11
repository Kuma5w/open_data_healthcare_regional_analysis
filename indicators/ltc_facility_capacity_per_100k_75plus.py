"""介護保険施設の定員（75歳以上人口10万人あたり、2024年10月1日）

指標カード: indicators/ltc_facility_capacity_per_100k_75plus.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
定員は在宅医療にかかる地域別データ集（令和6年のシート。介護サービス施設・事業所調査）の市区町村の値。
政令市の値を区に配る処理と地域へのまとめ方は chiiki_od.homecare と chiiki_od.areas による。
（介護老人保健施設 ＋ 介護老人福祉施設 ＋ 介護医療院の定員）÷ 75歳以上人口 × 10万。種類ごとの値も出す。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import homecare, inputs

YEAR, POPULATION = "r6", "population_jumin_r7"  # 定員は2024年10月1日。人口はそれに近い2025年1月1日
VALUE = "capacity_per_100k_75plus"
SCALE = 100_000
# 先頭が分子。値はデータ集の項目番号の列の和
SPEC = {
    "capacity": ["i62", "i63", "i68"],
    "capacity_roken": ["i62"],
    "capacity_tokuyo": ["i63"],
    "capacity_iryoin": ["i68"],
}


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"data": homecare.load(sample=sample), "population": inputs.population(POPULATION, sample=sample)}


def compute(data: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False) -> tuple[pd.DataFrame, list[str]]:
    res, notes = homecare.build(data, population, YEAR, SPEC, VALUE, unit, ward_level)
    pop = res["pop_75plus"].astype("Float64")
    for col in ["capacity_roken", "capacity_tokuyo", "capacity_iryoin"]:
        res[f"{col}_per_100k_75plus"] = (res[col] / pop.where(pop > 0) * SCALE).round(1)
    return res, notes
