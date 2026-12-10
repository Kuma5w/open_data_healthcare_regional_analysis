"""2040年の人口で見た、駅・バス停の近くに住む人口の割合（駅から800m・バス停から300m 以内、運行本数は考えない基準の版）

指標カード: indicators/near_transit_pop_share_2040.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。

500mメッシュ × 市区町村ごとの「範囲に住む割合」と2040年の人口は chiiki-od transit-coverage が作る
data/processed/transit_coverage_2040.parquet（chiiki_od.transit の mesh_parts の説明を参照）。ここでは、
割合 × 人口を範囲に住む人口として市区町村（政令市は区）ごとに足し、市区町村の2040年の人口（総数・65歳以上・75歳以上）を
2040年の推計人口の指標（population_projection_2040、chiiki_od.projection）と同じ値にそろえてから、
市区町村・二次医療圏・構想区域・都道府県へまとめる。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import areas, census_small_area, codes, demand, paths, transit
from chiiki_od import projection as proj

VALUE = "near_transit_2040_pct"
YEAR = transit.MESH_YEAR
# 市区町村ごとに足す列（人口とその範囲に住む人口）
COUNTS = ["pop_2040", "near_2040", "near_rail_2040", "near_bus_2040", "pop65_2040", "near65_2040", "pop75_2040", "near75_2040",
          "pop_2020", "near_2020", "pop_fallback"]
SCALE = {"pop_2040": "total", "near_2040": "total", "near_rail_2040": "total", "near_bus_2040": "total", "pop_fallback": "total",
         "pop65_2040": "65plus", "near65_2040": "65plus", "pop75_2040": "75plus", "near75_2040": "75plus"}


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    if sample:
        cov = pd.read_csv(paths.FIXTURES / "transit_coverage_2040_sample.csv", dtype={"pref_code": str, "mesh_id": str, "code5": str})
        pj = pd.read_csv(paths.FIXTURES / demand.SAMPLES[demand.PROJECTION], dtype={"code5": str, "kind": str},
                         encoding="utf-8-sig")
    else:
        f = paths.PROCESSED / f"{transit.OUTPUT_2040}.parquet"
        if not f.exists():
            raise FileNotFoundError(f"{f.relative_to(paths.ROOT)} がありません。先に chiiki-od transit-coverage を実行してください")
        cov = pd.read_parquet(f)
        pj = pd.read_parquet(paths.PROCESSED / f"{demand.PROJECTION}.parquet")
    return {"coverage": cov, "projection": pj, "census_age": census_small_area.load(census_small_area.AGE, sample=sample)}


def _pct(num: pd.Series, den: pd.Series) -> pd.Series:
    d = den.astype("Float64")
    return (num.astype("Float64") / d.where(d > 0) * 100).round(1)


def municipal(coverage: pd.DataFrame, projection: pd.DataFrame, census_age: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """市区町村（政令市は区、いまのコード）ごとの人口と範囲に住む人口。2040年の人口は社人研の推計（projection）にそろえる。"""
    c = coverage.copy()
    s = c["share_any"].fillna(0)
    c["near_2040"] = s * c["pop_2040"]
    c["near_rail_2040"] = c["share_rail"].fillna(0) * c["pop_2040"]
    c["near_bus_2040"] = c["share_bus"].fillna(0) * c["pop_2040"]
    c["near65_2040"] = s * c["pop65_2040"]
    c["near75_2040"] = s * c["pop75_2040"]
    c["near_2020"] = s * c["pop_2020"]
    c["pop_fallback"] = c["pop_2040"].where(c["basis"] != "基本単位区", 0)
    c["code5"], notes = areas.to_current(c["code5"])
    m = c.groupby("code5")[COUNTS].sum()
    pj, n = proj.municipal(projection, census_age, (YEAR,))
    notes += n
    pj = pj.set_index("code5")
    if (miss := sorted(set(pj.index) - set(m.index))):
        raise ValueError(f"メッシュのない市区町村があります：{', '.join(miss[:5])}")
    mesh_cols = {"total": "pop_2040", "65plus": "pop65_2040", "75plus": "pop75_2040"}
    factors = {g: (pj[f"pop_{g}"].reindex(m.index) / m[col].where(m[col] > 0)).fillna(1) for g, col in mesh_cols.items()}
    dev = (factors["total"] - 1).abs()
    rest = dev.drop(index=list(demand.HAMADORI), errors="ignore")
    notes.append(f"市区町村ごとの2040年の人口を、2040年の推計人口の指標（社人研）と同じ値にそろえた。メッシュの合計との差は、"
                 f"浜通り地域を除いて中央値 {rest.median() * 100:.2f}％、最大 {rest.max() * 100:.1f}％（{rest.idxmax()}）。"
                 f"浜通り地域はメッシュでも1地域なので、令和2年の基本単位区の人口で市町村に分けたものと、令和7年国勢調査の割合で分けた推計人口の差が大きい"
                 f"（最大 {dev.reindex(list(demand.HAMADORI)).max() * 100:.0f}％）")
    for col, g in SCALE.items():
        m[col] = m[col] * factors[g]
    # メッシュでは人口が0なのに、推計人口がある市区町村（令和2年に人が住んでいなかった双葉町）：
    # 人口は推計人口、範囲に住む割合はその市区町村のメッシュの割合の平均（面積などで出したもの）を当てる
    zero = [code for code in m.index if m.at[code, "pop_2040"] <= 0 and pj.at[code, "pop_total"] > 0]
    if zero:
        share = c.groupby("code5")[["share_any", "share_rail", "share_bus"]].mean()
        for code in zero:
            for col, g in SCALE.items():
                if col.startswith("pop"):
                    m.at[code, col] = pj.at[code, f"pop_{g}"]
            sh = share.loc[code]
            m.at[code, "near_2040"] = m.at[code, "pop_2040"] * sh["share_any"]
            m.at[code, "near_rail_2040"] = m.at[code, "pop_2040"] * sh["share_rail"]
            m.at[code, "near_bus_2040"] = m.at[code, "pop_2040"] * sh["share_bus"]
            m.at[code, "near65_2040"] = m.at[code, "pop65_2040"] * sh["share_any"]
            m.at[code, "near75_2040"] = m.at[code, "pop75_2040"] * sh["share_any"]
            m.at[code, "pop_fallback"] = m.at[code, "pop_2040"]
        notes.append(f"メッシュでは2040年の人口が0なのに推計人口がある市区町村 {len(zero)}（{', '.join(zero)}）は、"
                     "その市区町村にかかるメッシュの割合の平均を当てた（列 fallback_pct に入る）")
    return m.reset_index(), notes


def compute(
    coverage: pd.DataFrame,
    projection: pd.DataFrame,
    census_age: pd.DataFrame,
    unit: str | None = "municipality",
    ward_level: bool = False,
) -> tuple[pd.DataFrame, list[str]]:
    """2040年に駅800m・バス停300m のどちらかの範囲に住む人口 ÷ 2040年の人口 × 100（％）。

    列：area_code・area_name・pop_near_transit_2040・pop_2040・near_transit_2040_pct・65歳以上・75歳以上の同じ組・
    near_rail_2040_pct・near_bus_2040_pct・near_transit_2020_pct（同じ方法で2020年の人口に当てた割合）・change_2020_2040_pt・fallback_pct
    """
    unit = unit or "municipality"
    m, notes = municipal(coverage, projection, census_age)
    if unit == "municipality":
        key = m["code5"] if ward_level else m["code5"].map(codes.ward_to_city)
        res = m.assign(area_code=key).groupby("area_code", as_index=False)[COUNTS].sum()
        ref = areas.koso_reference().set_index("municipality_code5")["municipality_name"].to_dict()
        cities = codes.designated_cities()
        res.insert(1, "area_name", res["area_code"].map(lambda c: cities.get(c) or ref.get(c)))
    elif unit in areas.AREA_UNITS:
        res, n = areas.to_unit(m.rename(columns={"code5": "municipality_code"}), COUNTS, unit)
        notes += n
    else:
        raise ValueError(f"集計単位 {unit!r} には対応していません（{', '.join(areas.AREA_UNITS)}）")
    if (miss := res["area_name"].isna()).any():
        raise ValueError(f"名前の分からない地域があります：{', '.join(res.loc[miss, 'area_code'].head(5))}")
    res[VALUE] = _pct(res["near_2040"], res["pop_2040"])
    res["near_transit_65_2040_pct"] = _pct(res["near65_2040"], res["pop65_2040"])
    res["near_transit_75_2040_pct"] = _pct(res["near75_2040"], res["pop75_2040"])
    res["near_rail_2040_pct"] = _pct(res["near_rail_2040"], res["pop_2040"])
    res["near_bus_2040_pct"] = _pct(res["near_bus_2040"], res["pop_2040"])
    res["near_transit_2020_pct"] = _pct(res["near_2020"], res["pop_2020"])
    res["change_2020_2040_pt"] = (res[VALUE] - res["near_transit_2020_pct"]).round(1)
    res["fallback_pct"] = _pct(res["pop_fallback"], res["pop_2040"])
    for col in ("near_2040", "pop_2040", "near65_2040", "pop65_2040", "near75_2040", "pop75_2040"):
        res[col] = res[col].astype("Float64").round(0).astype("Int64")
    res = res.rename(columns={"near_2040": "pop_near_transit_2040", "near65_2040": "pop65_near_transit_2040",
                              "near75_2040": "pop75_near_transit_2040"})
    keep = ["area_code", "area_name", "pop_near_transit_2040", "pop_2040", VALUE, "pop65_near_transit_2040", "pop65_2040",
            "near_transit_65_2040_pct", "pop75_near_transit_2040", "pop75_2040", "near_transit_75_2040_pct",
            "near_rail_2040_pct", "near_bus_2040_pct", "near_transit_2020_pct", "change_2020_2040_pt", "fallback_pct"]
    return res[keep].sort_values("area_code").reset_index(drop=True), [*notes, *transit.NOTES[:1], *transit.NOTES_2040]
