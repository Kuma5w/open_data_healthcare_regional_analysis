"""人口10万人あたり高度急性期・急性期の許可病床数（病床機能報告・令和7年度）

指標カード: indicators/acute_beds_per_100k.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
病床のまとめ方は chiiki_od.bfr.beds_by_function、人口の付け方は chiiki_od.bfr.with_population による。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import inputs
from chiiki_od.bfr import beds_by_function, per, with_population

POPULATION = "population_jumin_r7"  # 病床機能報告の時点（2025年7月1日）に近い令和7年1月1日
SCALE = 100_000


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"wards": inputs.bfr_wards(sample=sample), "population": inputs.population(POPULATION, sample=sample)}


def compute(wards: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki") -> tuple[pd.DataFrame, list[str]]:
    beds, notes = beds_by_function(wards, unit)
    beds["beds_acute_all"] = beds["beds_high_acute"] + beds["beds_acute"]
    res, more = with_population(beds, population, ["beds_acute_all", "beds_high_acute", "beds_acute"], "pop_total", unit)
    res["acute_beds_per_100k"] = per(res["beds_acute_all"], res["pop_total"], SCALE, 1)
    res["high_acute_beds_per_100k"] = per(res["beds_high_acute"], res["pop_total"], SCALE, 1)
    res["acute_only_beds_per_100k"] = per(res["beds_acute"], res["pop_total"], SCALE, 1)
    tot = res[["beds_acute_all", "pop_total"]].sum()
    notes = [*notes, *more, f"全国 {tot['beds_acute_all'] / tot['pop_total'] * SCALE:.1f}（人口10万人あたり、{int(tot['beds_acute_all']):,}床）"]
    cols = ["area_code", "area_name", "beds_acute_all", "beds_high_acute", "beds_acute", "pop_total",
            "acute_beds_per_100k", "high_acute_beds_per_100k", "acute_only_beds_per_100k"]
    return res[cols], notes
