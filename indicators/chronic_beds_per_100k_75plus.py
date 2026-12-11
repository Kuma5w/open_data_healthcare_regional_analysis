"""75歳以上人口10万人あたり慢性期の許可病床数（病床機能報告・令和7年度）

指標カード: indicators/chronic_beds_per_100k_75plus.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
病床のまとめ方は chiiki_od.bfr.beds_by_function、人口の付け方は chiiki_od.bfr.with_population による。
療養病床（医療施設調査）は別の指標 ltc_beds_per_100k_75plus。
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
    res, more = with_population(beds, population, ["beds_chronic"], "pop_75plus", unit)
    res["chronic_beds_per_100k_75plus"] = per(res["beds_chronic"], res["pop_75plus"], SCALE, 1)
    tot = res[["beds_chronic", "pop_75plus"]].sum()
    notes = [*notes, *more, f"全国 {tot['beds_chronic'] / tot['pop_75plus'] * SCALE:.1f}（75歳以上人口10万人あたり、{int(tot['beds_chronic']):,}床）"]
    return res[["area_code", "area_name", "beds_chronic", "pop_75plus", "chronic_beds_per_100k_75plus"]], notes
