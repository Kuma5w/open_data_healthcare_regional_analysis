"""緊急手術の件数の目安（手術の休日・時間外・深夜加算の算定件数、人口10万人あたり、病院）

指標カード: indicators/emergency_surgeries_per_100k.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
病院ごとの実績の読み込み、地域へのまとめ方、集まり方の列は chiiki_od.acute_care の共通処理による。
（手術の休日加算1・2 ＋ 時間外加算1・2 ＋ 深夜加算1・2 の算定件数）÷ 人口 × 10万。手術総数に占める割合も列に出す。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import acute_care

# 先頭が分子。内訳（休日・時間外・深夜）と、手術総数・全身麻酔の手術件数も地域ごとに足す
COUNTS = ["emergency_surgeries", *acute_care.EMERGENCY_PARTS, "surgeries", "ga_surgeries"]
VALUE = "emergency_surgeries_per_100k"


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return acute_care.load_inputs(sample=sample)


def compute(
    hospitals: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False
) -> tuple[pd.DataFrame, list[str]]:
    res, notes = acute_care.build(hospitals, population, unit, ward_level, COUNTS, VALUE)
    res["emergency_share_pct"] = acute_care.ratio(res, "emergency_surgeries", "surgeries", 100, 1)
    if unit != "facility":
        tot = res[["emergency_surgeries", "surgeries"]].sum()
        notes.append(f"全国の緊急手術の件数の目安 {int(tot['emergency_surgeries']):,}件（手術総数の {tot['emergency_surgeries'] / tot['surgeries'] * 100:.1f}％）")
    na = int(hospitals["emergency_surgeries"].isna().sum())
    if na:
        notes.append(f"様式2 に行がなく加算の件数が分からない病院 {na}（地域の値では0として足した）")
    return res, notes
