"""85歳以上人口の割合（住民基本台帳 年齢階級別人口、令和8年1月1日）

指標カード: indicators/pop_85plus_share.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
85歳以上人口は5歳階級（85〜89歳・90〜94歳・95〜99歳・100歳以上）を足したもの。
市区町村・二次医療圏・構想区域・都道府県へのまとめ方は chiiki_od.areas の共通処理による。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import areas, inputs

POPULATION = "population_jumin_r8"
AGES_85PLUS = ["age_85_89", "age_90_94", "age_95_99", "age_100plus"]
NUM, DEN, VALUE = "pop_85plus", "pop_total", "share_85plus"


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"population": inputs.population(POPULATION, sample=sample)}


def compute(
    population: pd.DataFrame, unit: str = "municipality", ward_level: bool = False
) -> tuple[pd.DataFrame, list[str]]:
    p = population.copy()
    for c in AGES_85PLUS:
        p[c] = pd.to_numeric(p[c]).astype("Int64")
    p[NUM] = p[AGES_85PLUS].sum(axis=1).astype("Int64")
    counts = areas.population_units(p)[["municipality_code", NUM]].rename(columns={"municipality_code": "code5"})
    res, notes = areas.rate_by_unit(counts, p, [NUM], DEN, VALUE, 100, 1, unit, ward_level=ward_level)
    if "age_sum_gap" in p.columns:
        gap = areas.population_units(p)["age_sum_gap"].astype("Float64").fillna(0)
        if (n := int((gap != 0).sum())):
            notes.append(f"外国人住民の年齢内訳が公表されていない市区町村 {n} 件（年齢階級の合計が総数より {int(gap.sum()):,}人少ない）は、"
                         "85歳以上人口がわずかに少なく数えられる")
    return res, notes
