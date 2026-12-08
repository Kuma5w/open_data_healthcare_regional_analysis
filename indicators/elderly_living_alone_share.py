"""一人暮らしの高齢者の割合（65歳以上人口に占める65歳以上の単独世帯）

指標カード: indicators/elderly_living_alone_share.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
分子・分母はどちらも令和7年国勢調査 小地域集計（chiiki_od.census_small_area）の市区町村（政令市は区）の行。
市区町村・二次医療圏・構想区域・都道府県へのまとめ方は chiiki_od.areas の共通処理による。

町丁字ごとの値は、サイトには載せず、手元で CSV に書き出す：
    chiiki-od run elderly_living_alone_share --small-area   # data/outputs/elderly_living_alone_share_small_area.csv
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import areas, census_small_area

NUM, DEN, VALUE = "elderly_single", "pop_65plus", "living_alone_pct"
UNKNOWN = "age_unknown_pct"


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {
        "households": census_small_area.load(census_small_area.HOUSEHOLDS, sample=sample),
        "age": census_small_area.load(census_small_area.AGE, sample=sample),
    }


def _pct(num: pd.Series, den: pd.Series) -> pd.Series:
    d = den.astype("Float64")
    return (num.astype("Float64") / d.where(d > 0) * 100).round(1)


def compute(
    households: pd.DataFrame,
    age: pd.DataFrame,
    unit: str | None = "municipality",
    ward_level: bool = False,
    small_area: bool = False,
) -> tuple[pd.DataFrame, list[str]]:
    if small_area:
        return _small_areas(households, age)
    unit = unit or "municipality"
    num = census_small_area.municipal(households, "all", [NUM]).rename(columns={"municipality_code": "code5"})
    den = census_small_area.municipal(age, "total", ["age_65plus"]).rename(columns={"age_65plus": DEN})
    if set(num["code5"]) != set(den["municipality_code"]):
        raise ValueError("第3表と第6-1表で、市区町村の行が一致しません")
    res, notes = areas.rate_by_unit(num, den, [NUM], DEN, VALUE, 100, 1, unit, ward_level=ward_level)
    # 値の確からしさの目安：年齢「不詳」の人の割合（原数値では、年齢不詳の人は分子にも分母にも入らない）
    unk = census_small_area.municipal(age, "total", ["age_unknown", "total"])
    q, _ = areas.rate_by_unit(
        unk.rename(columns={"municipality_code": "code5"}), unk, ["age_unknown"], "total", UNKNOWN, 100, 1, unit, ward_level=ward_level
    )
    res = res.merge(q[["area_code", UNKNOWN]], on="area_code", how="left", validate="one_to_one")
    notes.append("分子・分母とも令和7年国勢調査（2025年10月1日）の原数値。年齢「不詳」の人は分子にも分母にも入らない")
    return res, notes


def _small_areas(households: pd.DataFrame, age: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """町丁字ごとの値（レベル2〜4。レベル4はレベル3の内訳）。秘匿の地域は欠損。"""
    h = census_small_area.small_areas(households, "all", [NUM])
    a = census_small_area.small_areas(age, "total", ["age_65plus"])[["key_code", "age_65plus"]].rename(columns={"age_65plus": DEN})
    res = h.merge(a, on="key_code", how="outer", validate="one_to_one")
    res[VALUE] = _pct(res[NUM], res[DEN])
    notes = [
        f"町丁字など {len(res):,} 行（レベル2 {int((res.level == 2).sum()):,}、レベル3 {int((res.level == 3).sum()):,}、レベル4 {int((res.level == 4).sum()):,}）",
        "レベル4（丁目）はレベル3（大字）の内訳。足し上げるときはレベル2とレベル3だけを使う",
        f"秘匿の地域 {int(res['secret'].eq('秘匿地域').sum()):,} 行は値が欠損（値は秘匿先の地域に合算されている）",
    ]
    return res.sort_values("key_code").reset_index(drop=True), notes
