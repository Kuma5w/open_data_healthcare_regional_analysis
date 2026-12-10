"""救急車の受入件数（人口10万人あたり、病院）

指標カード: indicators/ambulance_per_100k.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
病院ごとの実績の読み込み、地域へのまとめ方、集まり方の列、急性期病院A・B基準（実績）の目安は chiiki_od.acute_care の共通処理による。
救急車の受入件数 ÷ 人口 × 10万。救急車の受入件数 ÷ 全身麻酔の手術件数（ambulance_ga_ratio）も列に出す。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import acute_care

COUNTS = ["ambulance", "ga_surgeries"]  # 先頭が分子
VALUE = "ambulance_per_100k"


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return acute_care.load_inputs(sample=sample)


def compute(
    hospitals: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False
) -> tuple[pd.DataFrame, list[str]]:
    res, notes = acute_care.build(hospitals, population, unit, ward_level, COUNTS, VALUE, with_ab=True)
    res["ambulance_ga_ratio"] = acute_care.ratio(res, "ambulance", "ga_surgeries", 1, 2)
    return res, notes
