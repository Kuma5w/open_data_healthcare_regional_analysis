"""高齢夫婦のみの世帯の割合（一般世帯に占める夫65歳以上・妻60歳以上の夫婦のみの世帯）

指標カード: indicators/elderly_couple_household_share.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
一般世帯に占める高齢夫婦のみの世帯（夫65歳以上・妻60歳以上の夫婦のみの一般世帯）の割合。分子・分母とも令和7年国勢調査 小地域集計 第6-1表の市区町村（政令市は区）の行で、
計算は chiiki_od.census_small_area.household_share（市区町村・二次医療圏・構想区域・都道府県へのまとめ方は chiiki_od.areas）。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import census_small_area

CATEGORY, COLUMN = "all", "elderly_couple_only"  # 第6-1表の区分と列
NUM, VALUE = "hh_elderly_couple", "elderly_couple_hh_pct"


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {
        "households": census_small_area.load(census_small_area.HOUSEHOLDS, sample=sample),
        "age": census_small_area.load(census_small_area.AGE, sample=sample),
    }


def compute(
    households: pd.DataFrame, age: pd.DataFrame, unit: str = "municipality", ward_level: bool = False
) -> tuple[pd.DataFrame, list[str]]:
    return census_small_area.household_share(households, age, CATEGORY, COLUMN, NUM, VALUE, unit, ward_level)
