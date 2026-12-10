"""夜間・休日に受診した患者延べ数（人口10万人あたり、病院）

指標カード: indicators/night_holiday_visits_per_100k.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
病院ごとの実績の読み込み、地域へのまとめ方、集まり方の列、急性期病院A・B基準（実績）の目安は chiiki_od.acute_care の共通処理による。
（夜間・時間外 ＋ 休日に受診した患者延べ数）÷ 人口 × 10万。うち診察後直ちに入院となった患者の割合（admitted_pct）も列に出す。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import acute_care

COUNTS = ["night_holiday_visits", "night_visits", "holiday_visits", "admitted"]  # 先頭が分子
VALUE = "night_holiday_visits_per_100k"


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return acute_care.load_inputs(sample=sample)


def compute(
    hospitals: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False
) -> tuple[pd.DataFrame, list[str]]:
    h = hospitals.assign(night_holiday_visits=hospitals["night_visits"] + hospitals["holiday_visits"],
                         admitted=hospitals["night_admitted"] + hospitals["holiday_admitted"])
    res, notes = acute_care.build(h, population, unit, ward_level, COUNTS, VALUE)
    res["admitted_pct"] = acute_care.ratio(res, "admitted", "night_holiday_visits", 100, 1)
    return res, notes
