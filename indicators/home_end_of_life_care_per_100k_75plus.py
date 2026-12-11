"""在宅での看取りの件数（75歳以上人口10万人あたり、2023年9月の1か月）

指標カード: indicators/home_end_of_life_care_per_100k_75plus.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
件数は在宅医療にかかる地域別データ集（令和5年のシート。医療施設調査の特別集計、2023年9月の1か月）の市区町村の値。
政令市の値を区に配ってから地域にまとめる処理は chiiki_od.homecare と chiiki_od.areas による。
（病院 ＋ 診療所の看取りの実施件数）÷ 75歳以上人口 × 10万。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import homecare, inputs

YEAR, POPULATION = "r5", "population_jumin_r6"  # 件数は2023年9月。人口はそれに近い2024年1月1日
VALUE = "end_of_life_care_per_100k_75plus"
# 先頭が分子。値はデータ集の項目番号の列の和
SPEC = {
    "end_of_life_care": ["i38", "i44"],
    "end_of_life_care_hospital": ["i38"],
    "end_of_life_care_clinic": ["i44"],
    "end_of_life_care_support": ["i40", "i46"],
    "end_of_life_care_other": ["i42", "i48"],
    "providers": ["i37", "i43"],
    "providers_hospital": ["i37"],
    "providers_clinic": ["i43"],
}


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"data": homecare.load(sample=sample), "population": inputs.population(POPULATION, sample=sample)}


def compute(data: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False) -> tuple[pd.DataFrame, list[str]]:
    res, notes = homecare.build(data, population, YEAR, SPEC, VALUE, unit, ward_level)
    res["support_share_pct"] = homecare.share(res, "end_of_life_care_support", "end_of_life_care")
    return res, notes
