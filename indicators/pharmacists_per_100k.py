"""薬局・医療施設従事薬剤師数（人口10万人あたり、令和6年12月31日）

指標カード: indicators/pharmacists_per_100k.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
薬剤師数は医師・歯科医師・薬剤師統計（令和6年）薬剤師 第14表の市区町村（政令市は区）の値で、主たる従業地による。
（薬局の従事者 ＋ 医療施設の従事者）÷ 総人口 × 10万。薬局・病院・診療所の内訳と、介護保険施設・大学・企業・行政などの薬剤師、総数も列に出す。
地域へのまとめ方は chiiki_od.doctor と chiiki_od.areas による（政令市は区のまま構想区域・二次医療圏にまとめる）。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import doctor, inputs

KIND = "pharmacist"
POPULATION = "population_jumin_r7"  # 統計は2024年12月31日。人口は翌日の2025年1月1日
VALUE = "pharmacists_per_100k"
# 先頭が分子。値は pharmacist_survey_r6 の列の和
COLS = {
    "pharmacy_med": ['pharmacy', 'med'],
    "pharmacy": ['pharmacy'],
    "med": ['med'],
    "hosp": ['hosp'],
    "clinic": ['clinic'],
    "pharmacists": ['pharmacists'],
    "ltc_facility": ['ltc_facility'],
    "university": ['university'],
    "industry": ['industry'],
    "public_health": ['public_health'],
}


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"data": doctor.load(sample=sample, kind=KIND), "population": inputs.population(POPULATION, sample=sample)}


def compute(data: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False) -> tuple[pd.DataFrame, list[str]]:
    res, notes = doctor.build(data, population, COLS, "pop_total", VALUE, unit, ward_level, kind=KIND)
    pop = res["pop_total"].astype("Float64")
    for col in ["pharmacy", "hosp", "clinic"]:
        res[f"{col}_per_100k"] = (res[col] / pop.where(pop > 0) * 100_000).round(1)
    return res, notes
