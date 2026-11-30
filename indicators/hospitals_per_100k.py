"""人口10万人あたり病院数

指標カード: indicators/hospitals_per_100k.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
市区町村・構想区域へのまとめ方と人口の扱いは chiiki_od.iryo_shisetsu と chiiki_od.areas の共通処理による。
年齢調整・2040年の需要あたり・可住地面積あたりの列は chiiki_od.demand.add_measures による（docs/datasets/demand_adjustment.md）。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import demand, iryo_shisetsu

COUNTS = ["hospitals", "general_hospitals", "psychiatric_hospitals", "emergency_hospitals"]  # 先頭が分子。残りは内訳（再掲）の列
WEIGHT = "inpatient"  # 年齢調整・2040年の需要に使う全国の受療率（chiiki_od.demand.WEIGHT_NOTES）


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {
        "facilities": iryo_shisetsu.load_facilities(sample=sample),
        "population": iryo_shisetsu.load_population(sample=sample),
        **demand.load_inputs(iryo_shisetsu.POPULATION, sample=sample),
    }


def compute(
    facilities: pd.DataFrame,
    population: pd.DataFrame,
    ward_level: bool = False,
    unit: str = "municipality",
    **demand_tables: pd.DataFrame,
) -> tuple[pd.DataFrame, list[str]]:
    res, notes = iryo_shisetsu.per_population(
        facilities, population, COUNTS, "hospitals_per_100k", unit, 2, ward_level=ward_level
    )
    res, more = demand.add_measures(
        res, unit, population, "pop_total", COUNTS[0], 100_000, 2, WEIGHT, demand_tables, "hospitals", ward_level=ward_level
    )
    return res, notes + more
