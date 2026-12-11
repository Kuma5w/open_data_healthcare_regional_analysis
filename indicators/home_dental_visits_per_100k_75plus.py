"""歯科訪問診療の件数（75歳以上人口10万人あたり、2023年9月の1か月、歯科診療所）

指標カード: indicators/home_dental_visits_per_100k_75plus.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
件数は在宅医療にかかる地域別データ集（令和5年のシート。医療施設調査の特別集計、2023年9月の1か月）の市区町村の値。
政令市の値を区に配ってから地域にまとめる処理は chiiki_od.homecare と chiiki_od.areas による。
（歯科診療所の歯科訪問診療の実施件数：居宅 ＋ 施設）÷ 75歳以上人口 × 10万。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import homecare, inputs

YEAR, POPULATION = "r5", "population_jumin_r6"  # 件数は2023年9月。人口はそれに近い2024年1月1日
VALUE = "dental_visits_per_100k_75plus"
# 先頭が分子。値はデータ集の項目番号の列の和
SPEC = {
    "dental_visits": ["i51", "i53"],
    "dental_visits_home": ["i51"],
    "dental_visits_facility": ["i53"],
    "dental_providers_home": ["i50"],
    "dental_providers_facility": ["i52"],
    "dental_clinics": ["i49"],
}


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"data": homecare.load(sample=sample), "population": inputs.population(POPULATION, sample=sample)}


def compute(data: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False) -> tuple[pd.DataFrame, list[str]]:
    res, notes = homecare.build(data, population, YEAR, SPEC, VALUE, unit, ward_level)
    res["home_share_pct"] = homecare.share(res, "dental_visits_home", "dental_visits")
    return res, notes
