"""全身麻酔の手術件数（人口10万人あたり、病院）

指標カード: indicators/ga_surgeries_per_100k.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
病院ごとの実績の読み込み、地域へのまとめ方、集まり方の列、急性期病院A・B基準（実績）の目安は chiiki_od.acute_care の共通処理による。
全身麻酔の手術件数 ÷ 人口 × 10万。手術総数と救急車の受入件数も列に出す。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import acute_care

COUNTS = ["ga_surgeries", "surgeries", "ambulance"]  # 先頭が分子
VALUE = "ga_surgeries_per_100k"


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return acute_care.load_inputs(sample=sample)


def compute(
    hospitals: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False
) -> tuple[pd.DataFrame, list[str]]:
    res, notes = acute_care.build(hospitals, population, unit, ward_level, COUNTS, VALUE, with_ab=True)
    na = int(hospitals["ga_surgeries"].isna().sum())
    if na:
        how = "医療機関の単位では空欄にした" if unit == "facility" else "地域の合計では0として足した"
        notes.append(f"全身麻酔の手術件数が分からない {na} 病院の件数は、{how}")
    return res, notes
