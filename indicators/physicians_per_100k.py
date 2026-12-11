"""医療施設従事医師数（人口10万人あたり、令和6年12月31日）

指標カード: indicators/physicians_per_100k.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
医師数は医師・歯科医師・薬剤師統計（令和6年）第22表・第25表の市区町村（政令市は区）の値で、主たる従業地による。
地域へのまとめ方は chiiki_od.doctor と chiiki_od.areas による（政令市は区のまま構想区域・二次医療圏にまとめる）。
医療施設（病院・診療所）の従事者 ÷ 総人口 × 10万。主たる業務の種別と、主たる診療科（全45区分）の人数も列に出す。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import doctor, inputs

POPULATION = "population_jumin_r7"  # 医師は2024年12月31日。人口は翌日の2025年1月1日
VALUE = "physicians_per_100k"
# 先頭が分子。値は doctor_survey_r6 の列の和
COLS = {
    "med": ["med"],
    "hosp": ["hosp"],
    "clinic": ["clinic"],
    "doctors": ["doctors"],
    "roken": ["roken"],
    "iryoin": ["iryoin"],
    "public_health": ["public_health"],
    "research": ["research", "nonclinical_univ", "nonclinical_grad"],
    "dept_internal": ["dept_internal"],
    "dept_respiratory": ["dept_respiratory"],
    "dept_cardiology": ["dept_cardiology"],
    "dept_gastroenterology": ["dept_gastroenterology"],
    "dept_nephrology": ["dept_nephrology"],
    "dept_neurology": ["dept_neurology"],
    "dept_diabetes": ["dept_diabetes"],
    "dept_hematology": ["dept_hematology"],
    "dept_dermatology": ["dept_dermatology"],
    "dept_allergy": ["dept_allergy"],
    "dept_rheumatology": ["dept_rheumatology"],
    "dept_infectious": ["dept_infectious"],
    "dept_pediatrics": ["dept_pediatrics"],
    "dept_psychiatry": ["dept_psychiatry"],
    "dept_psychosomatic": ["dept_psychosomatic"],
    "dept_surgery": ["dept_surgery"],
    "dept_thoracic_surgery": ["dept_thoracic_surgery"],
    "dept_cardiovascular_surgery": ["dept_cardiovascular_surgery"],
    "dept_breast_surgery": ["dept_breast_surgery"],
    "dept_tracheoesophageal_surgery": ["dept_tracheoesophageal_surgery"],
    "dept_gi_surgery": ["dept_gi_surgery"],
    "dept_urology": ["dept_urology"],
    "dept_anal_surgery": ["dept_anal_surgery"],
    "dept_neurosurgery": ["dept_neurosurgery"],
    "dept_orthopedics": ["dept_orthopedics"],
    "dept_plastic_surgery": ["dept_plastic_surgery"],
    "dept_cosmetic_surgery": ["dept_cosmetic_surgery"],
    "dept_ophthalmology": ["dept_ophthalmology"],
    "dept_otolaryngology": ["dept_otolaryngology"],
    "dept_pediatric_surgery": ["dept_pediatric_surgery"],
    "dept_obgyn": ["dept_obgyn"],
    "dept_obstetrics": ["dept_obstetrics"],
    "dept_gynecology": ["dept_gynecology"],
    "dept_rehabilitation": ["dept_rehabilitation"],
    "dept_radiology": ["dept_radiology"],
    "dept_anesthesiology": ["dept_anesthesiology"],
    "dept_pathology": ["dept_pathology"],
    "dept_laboratory": ["dept_laboratory"],
    "dept_emergency": ["dept_emergency"],
    "dept_intensive_care": ["dept_intensive_care"],
    "dept_resident": ["dept_resident"],
    "dept_all_departments": ["dept_all_departments"],
    "dept_other": ["dept_other"],
    "dept_unknown": ["dept_unknown"],
}


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"data": doctor.load(sample=sample), "population": inputs.population(POPULATION, sample=sample)}


def compute(data: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False) -> tuple[pd.DataFrame, list[str]]:
    res, notes = doctor.build(data, population, COLS, "pop_total", VALUE, unit, ward_level)
    pop = res["pop_total"].astype("Float64")
    for col in ["hosp", "clinic"]:
        res[f"{col}_per_100k"] = (res[col] / pop.where(pop > 0) * 100_000).round(1)
    return res, notes
