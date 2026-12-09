"""2040年の推計人口と増減（社人研 地域別将来推計人口・令和5年推計）

指標カード: indicators/population_projection_2040.yaml
意図・注意点はカードに書く。このファイルには計算だけを書く。
市区町村（政令市は区）ごとの年齢区分別の推計人口は chiiki_od.projection による（浜通り地域は国勢調査の割合で分ける）。
二次医療圏・構想区域・都道府県へのまとめ方は chiiki_od.areas の共通処理による。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import areas, census_small_area, codes, demand, paths
from chiiki_od import projection as proj

BASE, TARGET = demand.BASE_YEAR, demand.TARGET_YEAR  # 2025年・2040年
HUB_UNITS = ("koso_kuiki", "secondary_medical_area")
HUB_POPULATION = (300_000, 200_000)  # 急性期拠点機能：2040年の人口20万〜30万人につき1か所程度（ガイドライン）


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    if sample:
        pj = pd.read_csv(paths.FIXTURES / demand.SAMPLES[demand.PROJECTION], dtype={"code5": str, "kind": str},
                         encoding="utf-8-sig")
    else:
        pj = pd.read_parquet(paths.PROCESSED / f"{demand.PROJECTION}.parquet")
    return {"projection": pj, "census_age": census_small_area.load(census_small_area.AGE, sample=sample)}


def _names(unit: str, area_codes: pd.Series) -> pd.Series:
    if unit != "municipality":
        return area_codes.map(areas.area_names(unit))
    ref = areas.koso_reference().set_index("municipality_code5")["municipality_name"].to_dict()
    cities = codes.designated_cities()
    return area_codes.map(lambda c: cities.get(c) or ref.get(c))


def _name(group: str, what: str) -> str:
    """列名：総人口は pop_2025・pop_2040・pop_ratio_2040、ほかは pop_65plus_2025 など。"""
    return f"pop_{what}" if group == "total" else f"pop_{group}_{what}"


def compute(
    projection: pd.DataFrame, census_age: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False
) -> tuple[pd.DataFrame, list[str]]:
    m, notes = proj.municipal(projection, census_age, (BASE, TARGET))
    wide = m.pivot(index="code5", columns="year", values=[f"pop_{g}" for g in proj.GROUPS])
    wide.columns = [_name(c.removeprefix("pop_"), str(y)) for c, y in wide.columns]
    wide = wide.reset_index()
    vcols = [_name(g, str(y)) for g in proj.GROUPS for y in (BASE, TARGET)]

    if unit == "municipality":
        key = wide["code5"] if ward_level else wide["code5"].map(codes.ward_to_city)
        res = wide.assign(area_code=key).groupby("area_code", as_index=False)[vcols].sum()
        res.insert(1, "area_name", _names(unit, res["area_code"]))
    elif unit in areas.AREA_UNITS:
        res, n = areas.to_unit(wide.rename(columns={"code5": "municipality_code"}), vcols, unit)
        notes += n
    else:
        raise ValueError(f"集計単位 {unit!r} には対応していません（{', '.join(areas.AREA_UNITS)}）")
    if (miss := res["area_name"].isna()).any():
        raise ValueError(f"名前の分からない地域があります：{', '.join(res.loc[miss, 'area_code'].head(5))}")

    cols = ["area_code", "area_name"]
    for g in proj.GROUPS:
        base, target, ratio = _name(g, str(BASE)), _name(g, str(TARGET)), _name(g, f"ratio_{TARGET}")
        b = res[base].astype("Float64")
        res[ratio] = (res[target].astype("Float64") / b.where(b > 0)).round(3)
        res[base] = res[base].astype("Float64").round(0).astype("Int64")
        res[target] = res[target].astype("Float64").round(0).astype("Int64")
        cols += [base, target, ratio]
    if unit in HUB_UNITS:
        for size in HUB_POPULATION:
            col = f"acute_hub_per_{size // 10_000 * 10}k"
            res[col] = (res[_name("total", str(TARGET))].astype("Float64") / size).round(2)
            cols.append(col)

    t = res[[_name("total", str(BASE)), _name("total", str(TARGET))]].astype(float).sum()
    notes.append(f"全国 {BASE}年 {t.iloc[0]:,.0f}人 → {TARGET}年 {t.iloc[1]:,.0f}人（{t.iloc[1] / t.iloc[0]:.3f}倍、"
                 f"{len(res)} {areas.UNIT_WORDS[unit]}）")
    return res[cols].sort_values("area_code").reset_index(drop=True), notes
