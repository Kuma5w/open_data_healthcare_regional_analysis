"""75歳以上人口10万人あたり療養病床数（医療施設調査、病院と一般診療所）

指標カード: indicators/ltc_beds_per_100k_75plus.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
市区町村の値を二次医療圏・構想区域・都道府県にまとめる方法と人口の扱いは chiiki_od.iryo_shisetsu と chiiki_od.areas の共通処理による。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import areas, iryo_shisetsu

COUNTS = ["ltc_beds", "ltc_beds_hospital", "ltc_beds_clinic"]  # 先頭が分子
VALUE = "ltc_beds_per_100k_75plus"


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"facilities": iryo_shisetsu.load_facilities(sample=sample), "population": iryo_shisetsu.load_population(sample=sample)}


def compute(
    facilities: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False
) -> tuple[pd.DataFrame, list[str]]:
    f = pd.DataFrame({"code5": facilities["municipality_code"]})
    f["ltc_beds_hospital"] = pd.to_numeric(facilities["beds_ltc"]).fillna(0).astype("Int64")
    f["ltc_beds_clinic"] = pd.to_numeric(facilities["clinic_ltc_beds"]).fillna(0).astype("Int64")
    f["ltc_beds"] = f["ltc_beds_hospital"] + f["ltc_beds_clinic"]
    res, notes = areas.rate_by_unit(f, population, COUNTS, "pop_75plus", VALUE, 100_000, 1, unit, ward_level=ward_level)
    zero = int((res["ltc_beds"] == 0).sum())
    return res, [*notes, f"療養病床が0の{areas.UNIT_WORDS[unit]} {zero} 件"]
