"""病院の歯科医師数（人口10万人あたり、令和6年12月31日）

指標カード: indicators/hospital_dentists_per_100k.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
歯科医師数は医師・歯科医師・薬剤師統計（令和6年）歯科医師 第22表の市区町村（政令市は区）の値で、主たる従業地による。
病院（医育機関附属の病院を含む）の従事者 ÷ 総人口 × 10万。医療施設従事歯科医師数に占める割合も出す。
地域へのまとめ方は chiiki_od.doctor と chiiki_od.areas による（政令市は区のまま構想区域・二次医療圏にまとめる）。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import doctor, inputs

KIND = "dentist"
POPULATION = "population_jumin_r7"  # 統計は2024年12月31日。人口は翌日の2025年1月1日
VALUE = "hospital_dentists_per_100k"
# 先頭が分子。値は dentist_survey_r6 の列の和
COLS = {
    "hosp": ['hosp'],
    "hosp_univ": ['hosp_univ'],
    "med": ['med'],
}


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"data": doctor.load(sample=sample, kind=KIND), "population": inputs.population(POPULATION, sample=sample)}


def compute(data: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False) -> tuple[pd.DataFrame, list[str]]:
    res, notes = doctor.build(data, population, COLS, "pop_total", VALUE, unit, ward_level, kind=KIND)
    base = res["med"].astype("Float64")
    res["hosp_share_pct"] = (res["hosp"] / base.where(base > 0) * 100).round(1)
    return res, notes
