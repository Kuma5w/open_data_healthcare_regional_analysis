"""居宅等で調剤業務を実施できる薬局の数（75歳以上人口10万人あたり、2024年12月1日）

指標カード: indicators/home_pharmacies_per_100k_75plus.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
薬局の数は在宅医療にかかる地域別データ集（令和6年のシート。薬局機能情報提供制度の特別集計）の市区町村の値。
政令市の値を区に配ってから地域にまとめる処理は chiiki_od.homecare と chiiki_od.areas による。
医療を受ける者の居宅等において行う調剤業務を実施可能な薬局の数 ÷ 75歳以上人口 × 10万。薬局の総数は総人口あたりも出す。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import areas, homecare, inputs

YEAR, POPULATION = "r6", "population_jumin_r7"  # 薬局は2024年12月1日。人口はそれに近い2025年1月1日
VALUE = "home_pharmacies_per_100k_75plus"
SPEC = {
    "home_pharmacies": ["i72"],
    "pharmacies": ["i69"],
    "pharmacies_24h": ["i70"],
    "pharmacies_rotation": ["i71"],
    "regional_pharmacies": ["i73"],
}


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"data": homecare.load(sample=sample), "population": inputs.population(POPULATION, sample=sample)}


def compute(data: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False) -> tuple[pd.DataFrame, list[str]]:
    cols = list(SPEC)
    c = homecare.counts(data, YEAR, SPEC)
    c["code5"], notes0 = areas.to_current(c["code5"])
    split, notes = areas.split_cities_to_wards(c, population, cols, "pop_75plus")
    notes = [*notes0, *notes]
    split[cols] = split[cols].fillna(0)
    res, n2 = areas.rate_by_unit(split, population, cols, "pop_75plus", VALUE, 100_000, 1, unit, ward_level=ward_level)
    # 薬局の総数は総人口あたりも（区への配り方は上と同じ）
    tot, _ = areas.rate_by_unit(split, population, ["pharmacies"], "pop_total", "pharmacies_per_100k", 100_000, 1, unit,
                                ward_level=ward_level)
    res = res.merge(tot[["area_code", "pop_total", "pharmacies_per_100k"]], on="area_code", how="left", validate="one_to_one")
    res["home_share_pct"] = homecare.share(res, "home_pharmacies", "pharmacies")
    notes = [*notes, *n2]
    if unit != "municipality" or ward_level:
        notes.append(homecare.designated_city_note())
    notes.append(f"データ集の市区町村の合計：居宅等で調剤できる薬局 {int(c['home_pharmacies'].sum()):,}、薬局 {int(c['pharmacies'].sum()):,}")
    return res, notes
