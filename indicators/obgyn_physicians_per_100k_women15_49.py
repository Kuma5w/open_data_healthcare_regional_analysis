"""産婦人科・産科・婦人科の医療施設従事医師数（15〜49歳女性人口10万人あたり、令和6年12月31日）

指標カード: indicators/obgyn_physicians_per_100k_women15_49.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
医師数は医師・歯科医師・薬剤師統計（令和6年）第25表の市区町村（政令市は区）の値で、主たる従業地・主たる診療科による。
地域へのまとめ方は chiiki_od.doctor と chiiki_od.areas による（政令市は区のまま構想区域・二次医療圏にまとめる）。
主たる診療科が産婦人科・産科・婦人科の医師 ÷ 15〜49歳の女性人口 × 10万。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import doctor

POPULATION = "population_jumin_r7"  # 医師は2024年12月31日。人口は翌日の2025年1月1日
POP_COL = "pop_women_15_49"
VALUE = "obgyn_per_100k"
# 先頭が分子。値は doctor_survey_r6 の列の和。最後の med は医療施設従事医師数（割合の分母）
COLS = {
    "obgyn": ["dept_obgyn", "dept_obstetrics", "dept_gynecology"],
    "dept_obgyn": ["dept_obgyn"],
    "dept_obstetrics": ["dept_obstetrics"],
    "dept_gynecology": ["dept_gynecology"],
    "med": ["med"],
}


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"data": doctor.load(sample=sample), "population": doctor.women_15_49(POPULATION, sample=sample)}


def compute(data: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False) -> tuple[pd.DataFrame, list[str]]:
    res, notes = doctor.build(data, population, COLS, POP_COL, VALUE, unit, ward_level)
    med = res["med"].astype("Float64")
    res["obgyn_share_pct"] = (res["obgyn"] / med.where(med > 0) * 100).round(1)
    return res, notes
