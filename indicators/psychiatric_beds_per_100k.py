"""人口10万人あたり精神病床数（医療施設調査）

指標カード: indicators/psychiatric_beds_per_100k.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
市区町村の値を二次医療圏・構想区域・都道府県にまとめる方法と人口の扱いは chiiki_od.iryo_shisetsu と chiiki_od.areas の共通処理による。
年齢調整・2040年の需要あたり・可住地面積あたりの列は chiiki_od.demand.add_measures による（docs/datasets/demand_adjustment.md）。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import demand, iryo_shisetsu

COUNTS = ["beds_psychiatric", "psychiatric_hospitals"]  # 先頭が分子。精神科病院数は目安の列
WEIGHT = "psychiatric"  # 年齢調整・2040年の需要に使う全国の受療率（chiiki_od.demand.WEIGHT_NOTES）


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
    unit: str = "koso_kuiki",
    **demand_tables: pd.DataFrame,
) -> tuple[pd.DataFrame, list[str]]:
    res, notes = iryo_shisetsu.per_population(
        facilities, population, COUNTS, "beds_psychiatric_per_100k", unit, 1, ward_level=ward_level, zero_word="精神病床"
    )
    res, more = demand.add_measures(
        res, unit, population, "pop_total", COUNTS[0], 100_000, 1, WEIGHT, demand_tables, "beds_psychiatric", ward_level=ward_level
    )
    return res, notes + more
