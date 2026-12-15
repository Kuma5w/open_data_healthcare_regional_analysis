"""往診の件数の推移（75歳以上人口10万人あたり、2014・2017・2020・2023年の各9月の1か月）

指標カード: indicators/house_calls_per_100k_75plus_trend.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
各時点の数え方は house_calls_per_100k_75plus と同じ。件数は在宅医療にかかる地域別データ集の平成26・29年、令和2・5年のシート
（医療施設調査の特別集計、各年9月の1か月）、分母は件数の月の翌年1月1日の住民基本台帳人口の75歳以上人口。
時点ごとの計算と、政令市の値を区に配る処理は chiiki_od.homecare.build_trend による。
（病院 ＋ 診療所の往診の実施件数）÷ 75歳以上人口 × 10万。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import homecare

VALUE = "house_calls_per_100k_75plus"
# 先頭が分子。値はデータ集の項目番号の列の和
SPEC = {
    "house_calls": ["i26", "i32"],
    "house_calls_hospital": ["i26"],
    "house_calls_clinic": ["i32"],
    "house_calls_support": ["i28", "i34"],
    "house_calls_other": ["i30", "i36"],
    "providers": ["i25", "i31"],
    "providers_hospital": ["i25"],
    "providers_clinic": ["i31"],
}


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return homecare.trend_inputs(sample=sample)


def compute(data: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False,
            **pops: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    res, notes = homecare.build_trend(data, SPEC, VALUE, unit, ward_level, **pops)
    res["support_share_pct"] = homecare.share(res, "house_calls_support", "house_calls")
    return res, notes
