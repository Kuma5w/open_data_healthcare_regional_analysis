"""75歳以上人口10万人あたり回復期病床数の推移（病床機能報告・令和3〜7年度、住民基本台帳人口・令和3〜7年）

指標カード: indicators/recovery_beds_per_100k_75plus_trend.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
各年の数え方は recovery_beds_per_100k_75plus と同じ（年齢調整などの列は作らない）。
病床は各年7月1日の医療機能、人口はその年の1月1日の住民基本台帳人口（令和7年度の指標と同じ組み合わせ）。
令和3〜6年度の病棟票は、列を令和7年度の列名に読み替えて使う（reference/bfr_item_map.csv）。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pandas as pd

from chiiki_od import areas, inputs
from chiiki_od.bfr import beds_by_function

# 時点（各年7月1日の医療機能）→（病棟票、同じ年の1月1日の人口）
YEARS = {
    "2021年": ("bed_function_report_r3_ward", "population_jumin_r3"),
    "2022年": ("bed_function_report_r4_ward", "population_jumin_r4"),
    "2023年": ("bed_function_report_r5_ward", "population_jumin_r5"),
    "2024年": ("bed_function_report_r6_ward", "population_jumin_r6"),
    "2025年": ("bed_function_report_r7_ward", "population_jumin_r7"),
}
SCALE = 100_000


def _share_trend():
    """二次医療圏の読み替えと合成サンプルは、回復期病床の割合の推移と同じものを使う。"""
    path = Path(__file__).with_name("recovery_bed_share_trend.py")
    spec = importlib.util.spec_from_file_location("recovery_bed_share_trend", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sample_pop(base: pd.DataFrame, back: int) -> pd.DataFrame:
    """合成サンプル：最新の年は令和7年のサンプルそのまま。back 年前ほど75歳以上人口を2%ずつ少なくする。"""
    p = base.copy()
    p["pop_75plus"] = (p["pop_75plus"].astype("Float64") * (1 - 0.02 * back)).round().astype("Int64")
    return p


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    if sample:
        share = _share_trend()
        wards, pop = inputs.bfr_wards(sample=True), inputs.population(YEARS["2025年"][1], sample=True)
        n = len(YEARS)
        return {
            **{f"wards_{y[:4]}": share._sample_year(wards, n - 1 - k) for k, y in enumerate(YEARS)},
            **{f"pop_{y[:4]}": _sample_pop(pop, n - 1 - k) for k, y in enumerate(YEARS)},
        }
    return {
        **{f"wards_{y[:4]}": inputs.bfr_wards(w) for y, (w, _) in YEARS.items()},
        **{f"pop_{y[:4]}": inputs.population(p) for y, (_, p) in YEARS.items()},
    }


def _one_year(wards: pd.DataFrame, population: pd.DataFrame, unit: str) -> tuple[pd.DataFrame, list[str]]:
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
    if (n := int(res["beds_recovery"].isna().sum())):
        notes.append(f"病棟票に病棟がない{word} {n} 件は回復期病床0とした")
    res["area_name"] = res["area_name"].fillna(res["area_name_beds"])
    res["beds_recovery"] = res["beds_recovery"].fillna(0).astype("Int64")
    res["pop_75plus"] = res["pop_75plus"].astype("Int64")
    return res[["area_code", "area_name", "beds_recovery", "pop_75plus"]], notes


def compute(unit: str = "koso_kuiki", **tables: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    share = _share_trend()
    frames, notes = [], []
    for key in sorted(k for k in tables if k.startswith("wards_")):
        y = key.removeprefix("wards_")
        year = f"{y}年"
        w = tables[key]
        if unit == "secondary_medical_area":
            w = share._current_secondary(w)
        t, n = _one_year(w, tables[f"pop_{y}"], unit)
        t.insert(2, "report_year", year)
        frames.append(t)
        notes += [f"{year}：{x}" for x in n]
        total = t[["beds_recovery", "pop_75plus"]].sum()
        notes.append(f"{year}：全体 {total['beds_recovery'] / total['pop_75plus'] * SCALE:.1f}（回復期 {int(total['beds_recovery']):,}床／75歳以上 {int(total['pop_75plus']):,}人）")
    t = pd.concat(frames, ignore_index=True)
    pop75 = t["pop_75plus"].astype("Float64")
    t["recovery_beds_per_100k_75plus"] = (t["beds_recovery"] / pop75.where(pop75 > 0) * SCALE).round(1)
    return t.sort_values(["area_code", "report_year"]).reset_index(drop=True), notes
