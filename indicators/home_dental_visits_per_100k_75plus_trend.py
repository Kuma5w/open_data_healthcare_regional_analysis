"""歯科訪問診療の件数の推移（75歳以上人口10万人あたり、2014・2017・2020・2023年の各9月の1か月、歯科診療所）

指標カード: indicators/home_dental_visits_per_100k_75plus_trend.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
各時点の数え方は home_dental_visits_per_100k_75plus と同じ。件数は在宅医療にかかる地域別データ集の平成26・29年、令和2・5年のシート
（医療施設調査の特別集計、各年9月の1か月）、分母は件数の月の翌年1月1日の住民基本台帳人口の75歳以上人口。
時点ごとの計算と、政令市の値を区に配る処理は chiiki_od.homecare.build_trend による。
（歯科診療所の歯科訪問診療の実施件数（居宅 ＋ 施設））÷ 75歳以上人口 × 10万。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import homecare

VALUE = "dental_visits_per_100k_75plus"
# 先頭が分子。値はデータ集の項目番号の列の和
SPEC = {
    "dental_visits": ["i51", "i53"],
    "dental_visits_home": ["i51"],
    "dental_visits_facility": ["i53"],
    "dental_providers_home": ["i50"],
    "dental_providers_facility": ["i52"],
}


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return homecare.trend_inputs(sample=sample)


def compute(data: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False,
            **pops: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    res, notes = homecare.build_trend(data, SPEC, VALUE, unit, ward_level, **pops)
    res["home_share_pct"] = homecare.share(res, "dental_visits_home", "dental_visits")
    return res, notes
