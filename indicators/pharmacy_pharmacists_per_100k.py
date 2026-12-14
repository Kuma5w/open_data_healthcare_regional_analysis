"""薬局の薬剤師数（人口10万人あたり、令和6年12月31日）

指標カード: indicators/pharmacy_pharmacists_per_100k.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
薬剤師数は医師・歯科医師・薬剤師統計（令和6年）薬剤師 第14表の市区町村（政令市は区）の値で、主たる従業地による。
薬局の従事者 ÷ 総人口 × 10万。管理者（開設者・勤務者）の数、薬局・医療施設従事薬剤師数に占める割合も出す。
地域へのまとめ方は chiiki_od.doctor と chiiki_od.areas による（政令市は区のまま構想区域・二次医療圏にまとめる）。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import doctor, inputs

KIND = "pharmacist"
POPULATION = "population_jumin_r7"  # 統計は2024年12月31日。人口は翌日の2025年1月1日
VALUE = "pharmacy_pharmacists_per_100k"
# 先頭が分子。値は pharmacist_survey_r6 の列の和
COLS = {
    "pharmacy": ['pharmacy'],
    "pharmacy_manager": ['pharmacy_owner_manager', 'pharmacy_employed_manager'],
    "pharmacy_med": ['pharmacy', 'med'],
}


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"data": doctor.load(sample=sample, kind=KIND), "population": inputs.population(POPULATION, sample=sample)}


def compute(data: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False) -> tuple[pd.DataFrame, list[str]]:
    res, notes = doctor.build(data, population, COLS, "pop_total", VALUE, unit, ward_level, kind=KIND)
    base = res["pharmacy_med"].astype("Float64")
    res["pharmacy_share_pct"] = (res["pharmacy"] / base.where(base > 0) * 100).round(1)
    return res, notes
