"""社人研の将来推計人口（令和5年推計）を、市区町村（政令市は区）ごとの年齢区分別の人口にする共通処理。

社人研は福島県の浜通り地域13市町村（いわき市・相馬市・南相馬市・双葉郡8町村・新地町・飯舘村）を1地域（07999）として
推計している（市町村別の値はない）。ここでは、令和7年国勢調査 小地域集計 第3表（2025年10月1日）の
男女・5歳階級別の人口の割合で、07999 の推計人口を13市町村に分ける（どの年も同じ割合）。
住民基本台帳は、住民票を残したまま避難している人を含むので使わない（国勢調査は、実際に住んでいる場所で数える）。

浜松市の再編前の7区（22131〜22137）は reference/municipality_mergers.csv でいまの区に読み替える（chiiki_od.areas.to_current）。
"""

from __future__ import annotations

import pandas as pd

from . import areas, census_small_area
from .demand import HAMADORI, HAMADORI_CODE, IPSS_AGES

# 年齢区分（列名の接尾辞 → 5歳階級の下限の範囲）。total は全年齢
GROUPS = {"total": (0, None), "15_64": (15, 64), "65plus": (65, None), "75plus": (75, None), "85plus": (85, None)}
GROUP_LABELS = {"total": "総人口", "15_64": "15〜64歳人口", "65plus": "65歳以上人口", "75plus": "75歳以上人口",
                "85plus": "85歳以上人口"}

# 社人研の5歳階級 → 国勢調査（小地域集計 第3表）の5歳階級
CENSUS_AGES = {a: [f"age_{int(a[:2])}_{int(a[3:])}"] for a in IPSS_AGES if a != "95plus"}
CENSUS_AGES["95plus"] = ["age_95_99", "age_100plus"]


def _lower(age: str) -> int:
    return int(age[:2])


def group_columns(group: str) -> list[str]:
    """年齢区分に入る社人研の5歳階級の列。"""
    lo, hi = GROUPS[group]
    return [f"age_{a}" for a in IPSS_AGES if _lower(a) >= lo and (hi is None or _lower(a) <= hi)]


def hamadori_shares(census_age: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """浜通り地域13市町村の、男女・5歳階級ごとの人口の割合（列 code5・sex・age・share。sex と age ごとに合計1）。

    国勢調査の年齢「不詳」の人は入らない。ある男女・年齢階級の13市町村の合計が0なら、その男女の総数の割合を使う。
    """
    notes: list[str] = []
    rows = []
    for sex in ("male", "female"):
        m = census_small_area.municipal(census_age, sex, ["total", *sorted({c for cs in CENSUS_AGES.values() for c in cs})])
        m = m[m["municipality_code"].isin(list(HAMADORI))].set_index("municipality_code")
        if set(m.index) != set(HAMADORI):
            raise ValueError(f"国勢調査に浜通り地域の市町村がそろっていません（{sorted(set(HAMADORI) - set(m.index))}）")
        total_share = m["total"].astype(float) / float(m["total"].sum())
        for age, cols in CENSUS_AGES.items():
            n = m[cols].astype("Float64").fillna(0).sum(axis=1).astype(float)
            share = n / n.sum() if n.sum() > 0 else total_share
            if n.sum() == 0:
                notes.append(f"浜通り地域の国勢調査の{sex}・{age}が0のため、総数の割合で分けた")
            rows += [{"code5": c, "sex": sex, "age": age, "share": s} for c, s in share.items()]
    return pd.DataFrame(rows), notes


def municipal(projection: pd.DataFrame, census_age: pd.DataFrame, years: tuple[int, ...]) -> tuple[pd.DataFrame, list[str]]:
    """市区町村（政令市は区）ごとの推計人口（列 code5・year と GROUPS の pop_<区分>。区分 total は pop_total）。

    男女別・5歳階級別の行から作る（男女計・年齢計の行は使わない）。浜通り地域は国勢調査の割合で13市町村に分ける。
    """
    notes: list[str] = []
    ages = [f"age_{a}" for a in IPSS_AGES]
    pj = projection[projection["kind"].isin(["0", "2", "3", "9"]) & projection["sex"].isin(["male", "female"])
                    & projection["year"].isin(list(years))].copy()
    pj["code5"], n = areas.to_current(pj["code5"])
    notes += [f"推計人口：{x}" for x in n]
    pj[ages] = pj[ages].astype("Float64").astype(float)

    ham = pj[pj["code5"] == HAMADORI_CODE]
    rest = pj[pj["code5"] != HAMADORI_CODE][["code5", "year", "sex", *ages]]
    if len(ham):
        shares, n = hamadori_shares(census_age)
        notes += n
        long = ham.melt(id_vars=["year", "sex"], value_vars=ages, var_name="age", value_name="pop")
        long["age"] = long["age"].str.removeprefix("age_")
        long = long.merge(shares, on=["sex", "age"], how="left")
        long["pop"] = long["pop"] * long["share"]
        split = long.pivot_table(index=["code5", "year", "sex"], columns="age", values="pop", aggfunc="sum").reset_index()
        split = split.rename(columns={a: f"age_{a}" for a in IPSS_AGES})
        rest = pd.concat([rest, split[["code5", "year", "sex", *ages]]], ignore_index=True)
        tot = ham[ham["year"] == years[0]][ages].to_numpy().sum()
        iwaki = split[(split["code5"] == "07204") & (split["year"] == years[0])][ages].to_numpy().sum()
        notes.append(
            f"福島県の浜通り地域（{len(HAMADORI)}市町村）は社人研の推計が1地域にまとめられているため、令和7年国勢調査の"
            f"男女・5歳階級別の人口の割合で13市町村に分けた（{years[0]}年のいわき市の割合 {iwaki / tot * 100:.1f}％）"
        )
    g = rest.groupby(["code5", "year"])
    out = pd.DataFrame({f"pop_{k}": g[group_columns(k)].sum().sum(axis=1) for k in GROUPS}).reset_index()
    return out, notes
