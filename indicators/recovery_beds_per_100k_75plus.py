"""75歳以上人口10万人あたり回復期病床数（病床機能報告・令和7年度）

指標カード: indicators/recovery_beds_per_100k_75plus.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
病床のまとめ方は chiiki_od.bfr.beds_by_function、人口のまとめ方は chiiki_od.areas による。
年齢調整・2040年の需要あたり・可住地面積あたりの列は chiiki_od.demand.add_measures による（docs/datasets/demand_adjustment.md）。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import areas, demand, inputs
from chiiki_od.bfr import beds_by_function

POPULATION = "population_jumin_r7"  # 病床機能報告の時点（2025年7月1日）に近い令和7年1月1日
SCALE = 100_000


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {
        "wards": inputs.bfr_wards(sample=sample),
        "population": inputs.population(POPULATION, sample=sample),
        **demand.load_inputs(POPULATION, sample=sample),
    }


def compute(
    wards: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", **demand_tables: pd.DataFrame
) -> tuple[pd.DataFrame, list[str]]:
    beds, notes = beds_by_function(wards, unit)
    if unit == "municipality":
        pop, pop_notes = areas.municipality_population(population, "pop_75plus")
        pop = pop.rename(columns={"code5": "area_code", "municipality_name": "area_name"})
    else:
        pop, pop_notes = areas.to_unit(areas.population_units(population), ["pop_75plus"], unit)
    notes += [f"人口：{n}" for n in pop_notes]

    word = areas.UNIT_WORDS[unit]
    res = pop.merge(beds[["area_code", "area_name", "beds_recovery"]], on="area_code", how="outer", suffixes=("", "_beds"))
    if (n := int(res["pop_75plus"].isna().sum())):
        notes.append(f"人口が対応しない{word} {n} 件（{', '.join(res.loc[res['pop_75plus'].isna(), 'area_code'].head(5))}）")
    no_beds = res["beds_recovery"].isna()
    if no_beds.any():
        notes.append(f"病棟票に病棟がない{word} {int(no_beds.sum())} 件は回復期病床0とした")
    res["area_name"] = res["area_name"].fillna(res["area_name_beds"])
    res["beds_recovery"] = res["beds_recovery"].fillna(0).astype("Int64")
    pop75 = res["pop_75plus"].astype("Float64")
    res["recovery_beds_per_100k_75plus"] = (res["beds_recovery"] / pop75.where(pop75 > 0) * SCALE).round(1)
    total = res[["beds_recovery", "pop_75plus"]].sum()
    notes.append(f"全体 {total['beds_recovery'] / total['pop_75plus'] * SCALE:.1f}（75歳以上人口10万人あたり）")
    out = res[["area_code", "area_name", "beds_recovery", "pop_75plus", "recovery_beds_per_100k_75plus"]]
    out, more = demand.add_measures(
        out, unit, population, "pop_75plus", "beds_recovery", SCALE, 1, "inpatient", demand_tables, "beds_recovery",
        min_age=75,
    )
    return out.sort_values("area_code").reset_index(drop=True), notes + more
