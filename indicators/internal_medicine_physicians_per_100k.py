"""内科系の医療施設従事医師数（人口10万人あたり、令和6年12月31日）

指標カード: indicators/internal_medicine_physicians_per_100k.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
医師数は医師・歯科医師・薬剤師統計（令和6年）第25表の市区町村（政令市は区）の値で、主たる従業地・主たる診療科による。
地域へのまとめ方は chiiki_od.doctor と chiiki_od.areas による（政令市は区のまま構想区域・二次医療圏にまとめる）。
内科・呼吸器内科・循環器内科・消化器内科・腎臓内科・脳神経内科・糖尿病内科・血液内科・感染症内科・アレルギー科・リウマチ科（主たる診療科）の医師 ÷ 総人口 × 10万。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import doctor, inputs

POPULATION = "population_jumin_r7"  # 医師は2024年12月31日。人口は翌日の2025年1月1日
POP_COL = "pop_total"
VALUE = "internal_medicine_per_100k"
# 先頭が分子。値は doctor_survey_r6 の列の和。最後の med は医療施設従事医師数（割合の分母）
COLS = {
    "internal_medicine": ["dept_internal", "dept_respiratory", "dept_cardiology", "dept_gastroenterology", "dept_nephrology", "dept_neurology", "dept_diabetes", "dept_hematology", "dept_infectious", "dept_allergy", "dept_rheumatology"],
    "dept_internal": ["dept_internal"],
    "dept_respiratory": ["dept_respiratory"],
    "dept_cardiology": ["dept_cardiology"],
    "dept_gastroenterology": ["dept_gastroenterology"],
    "dept_nephrology": ["dept_nephrology"],
    "dept_neurology": ["dept_neurology"],
    "dept_diabetes": ["dept_diabetes"],
    "dept_hematology": ["dept_hematology"],
    "dept_infectious": ["dept_infectious"],
    "dept_allergy": ["dept_allergy"],
    "dept_rheumatology": ["dept_rheumatology"],
    "med": ["med"],
}


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"data": doctor.load(sample=sample), "population": inputs.population(POPULATION, sample=sample)}


def compute(data: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False) -> tuple[pd.DataFrame, list[str]]:
    res, notes = doctor.build(data, population, COLS, POP_COL, VALUE, unit, ward_level)
    med = res["med"].astype("Float64")
    res["internal_medicine_share_pct"] = (res["internal_medicine"] / med.where(med > 0) * 100).round(1)
    return res, notes
