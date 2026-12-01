"""回復期病床の割合の推移（病床機能報告・令和3〜7年度）

指標カード: indicators/recovery_bed_share_trend.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
各年度の数え方は recovery_bed_share と同じ（chiiki_od.bfr.beds_by_function）。
令和3〜6年度の病棟票は、列を令和7年度の列名に読み替えて使う（reference/bfr_item_map.csv）。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import areas, inputs
from chiiki_od.bfr import beds_by_function

# 時点（各年7月1日の医療機能）→ 病棟票
YEARS = {
    "2021年": "bed_function_report_r3_ward",
    "2022年": "bed_function_report_r4_ward",
    "2023年": "bed_function_report_r5_ward",
    "2024年": "bed_function_report_r6_ward",
    "2025年": "bed_function_report_r7_ward",
}


def _sample_year(base: pd.DataFrame, back: int) -> pd.DataFrame:
    """合成サンプル：最新の時点は令和7年度のサンプルそのまま。back 年前ほど一般病床を3%ずつ多くする（推移の形を確かめるため）。"""
    w = base.copy()
    w["w019"] = (w["w019"].astype("Float64") * (1 + 0.03 * back)).round().astype("Int64")
    return w


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    if sample:
        base = inputs.bfr_wards(sample=True)
        return {f"wards_{y[:4]}": _sample_year(base, len(YEARS) - 1 - k) for k, y in enumerate(YEARS)}
    return {f"wards_{y[:4]}": inputs.bfr_wards(ds) for y, ds in YEARS.items()}


def _current_secondary(w: pd.DataFrame) -> pd.DataFrame:
    """二次医療圏は、構想区域から令和7年度の二次医療圏に読み替える。

    秋田県は令和6年度に二次医療圏を8から3に再編した。令和3年度の病棟票には二次医療圏の列がない。
    構想区域はどの年度も同じコードで、どの構想区域も1つの二次医療圏に収まる（reference/koso_kuiki.csv）。
    """
    ref = areas.koso_reference().drop_duplicates("koso_kuiki_code").set_index("koso_kuiki_code")
    return w.assign(secondary_area_code=w["koso_kuiki_code"].map(ref["secondary_area_code"]),
                    secondary_area_name=w["koso_kuiki_code"].map(ref["secondary_area_name"]))


def compute(unit: str = "koso_kuiki", **wards: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    frames, notes = [], []
    for key, w in wards.items():
        year = f"{key.removeprefix('wards_')}年"
        if unit == "secondary_medical_area":
            w = _current_secondary(w)
        t, n = beds_by_function(w, unit)
        t.insert(2, "report_year", year)
        frames.append(t)
        notes += [f"{year}：{x}" for x in n]
        total = t[["beds_recovery", "beds_active"]].sum()
        notes.append(f"{year}：全体の回復期の割合 {total['beds_recovery'] / total['beds_active'] * 100:.1f}%"
                     f"（回復期 {int(total['beds_recovery']):,}床／休棟を除く {int(total['beds_active']):,}床）")
    t = pd.concat(frames, ignore_index=True)
    active = t["beds_active"].astype("Float64")
    t["recovery_share_pct"] = (t["beds_recovery"] / active.where(active > 0) * 100).round(1)
    if (n := int((active == 0).sum())):
        notes.append(f"4機能の病床が0（休棟中だけ）の行 {n} 件は、割合を計算できないため値なし")
    return t.sort_values(["area_code", "report_year"]).reset_index(drop=True), notes
