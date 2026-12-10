"""駅・バス停の近くに住む人口の割合（駅から800m・バス停から300m 以内、運行本数は考えない基準の版）

指標カード: indicators/near_transit_pop_share.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。

町丁字（令和7年の地区）ごとの「範囲に住む割合」は chiiki-od transit-coverage が作る
data/processed/transit_coverage.parquet（chiiki_od.transit の説明を参照。基本単位区の人口を500mメッシュの2020年の人口に合わせて使う）。ここでは、地区ごとに
割合 × 令和7年の人口（総数・65歳以上）を範囲に住む人口として、市区町村（政令市は区）ごとに足し、
市区町村・二次医療圏・構想区域・都道府県へまとめる（chiiki_od.areas の共通処理）。

町丁字ごとの値は、サイトには載せず、手元で CSV に書き出す：
    chiiki-od run near_transit_pop_share --small-area   # data/outputs/near_transit_pop_share_small_area.csv
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import areas, paths, transit

VALUE = "near_transit_pct"


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    if sample:
        df = pd.read_csv(paths.FIXTURES / "transit_coverage_sample.csv", dtype={"pref_code": str, "municipality_code": str, "code": str})
    else:
        f = paths.PROCESSED / f"{transit.OUTPUT}.parquet"
        if not f.exists():
            raise FileNotFoundError(f"{f.relative_to(paths.ROOT)} がありません。先に chiiki-od transit-coverage を実行してください")
        df = pd.read_parquet(f)
    return {"coverage": df}


def _pct(num: pd.Series, den: pd.Series) -> pd.Series:
    d = den.astype("Float64")
    return (num.astype("Float64") / d.where(d > 0) * 100).round(1)


def _near(cov: pd.DataFrame) -> pd.DataFrame:
    c = cov.copy()
    c["near_total"] = c["share_any"].fillna(0) * c["pop_total"]
    c["near_65plus"] = c["share_any"].fillna(0) * c["pop_65plus"]
    c["near_rail"] = c["share_rail"].fillna(0) * c["pop_total"]
    c["near_bus"] = c["share_bus"].fillna(0) * c["pop_total"]
    c["pop_fallback"] = c["pop_total"].where(c["basis"] != "基本単位区", 0)
    return c


def compute(
    coverage: pd.DataFrame,
    unit: str | None = "municipality",
    ward_level: bool = False,
    small_area: bool = False,
) -> tuple[pd.DataFrame, list[str]]:
    """駅800m・バス停300m のどちらかの範囲に住む人口 ÷ 人口 × 100（％）。

    列：area_code・area_name・pop_near_transit・pop_total・near_transit_pct・pop65_near_transit・pop_65plus・
    near_transit_65_pct・near_rail_pct・near_bus_pct・fallback_pct（令和2年の基本単位区でなく、面積や市区町村の割合を当てた人口の割合）
    """
    unit = unit or "municipality"
    c = _near(coverage)
    if small_area:
        out = c[["pref_code", "municipality_code", "municipality_name", "code", "area_name", "unit_level", "basis",
                 "pop_total", "pop_65plus"]].copy()
        out[VALUE] = (c["share_any"] * 100).round(1)
        out["near_rail_pct"] = (c["share_rail"] * 100).round(1)
        out["near_bus_pct"] = (c["share_bus"] * 100).round(1)
        return out, [f"地区 {len(out):,}（令和7年の町丁字。町丁字の地図と同じつなぎ方）", *transit.NOTES]
    g = c.groupby("municipality_code").agg(
        municipality_name=("municipality_name", "first"), pop_total=("pop_total", "sum"), pop_65plus=("pop_65plus", "sum"),
        near_total=("near_total", "sum"), near_65plus=("near_65plus", "sum"), near_rail=("near_rail", "sum"),
        near_bus=("near_bus", "sum"), pop_fallback=("pop_fallback", "sum")).reset_index()
    for col in ("pop_total", "pop_65plus"):
        g[col] = g[col].round().astype("int64")
    n = g.rename(columns={"municipality_code": "code5"})
    for col in ("near_total", "near_65plus", "near_rail", "near_bus", "pop_fallback"):
        n[col] = n[col].round().astype("int64")
    pop = g[["municipality_code", "municipality_name", "pop_total", "pop_65plus"]]
    cols = ["near_total", "near_rail", "near_bus", "pop_fallback"]
    res, notes = areas.rate_by_unit(n, pop, cols, "pop_total", VALUE, 100, 1, unit, ward_level=ward_level)
    r65, _ = areas.rate_by_unit(n, pop.rename(columns={"pop_65plus": "pop65"}), ["near_65plus"], "pop65", "near_transit_65_pct",
                                100, 1, unit, ward_level=ward_level)
    res = res.merge(r65[["area_code", "near_65plus", "pop65", "near_transit_65_pct"]], on="area_code", how="left", validate="one_to_one")
    res["near_rail_pct"] = _pct(res["near_rail"], res["pop_total"])
    res["near_bus_pct"] = _pct(res["near_bus"], res["pop_total"])
    res["fallback_pct"] = _pct(res["pop_fallback"], res["pop_total"])
    res = res.rename(columns={"near_total": "pop_near_transit", "near_65plus": "pop65_near_transit", "pop65": "pop_65plus"})
    keep = ["area_code", "area_name", "pop_near_transit", "pop_total", VALUE, "pop65_near_transit", "pop_65plus",
            "near_transit_65_pct", "near_rail_pct", "near_bus_pct", "fallback_pct"]
    return res[keep], [*notes, *transit.NOTES]
