"""市区町村の値を、二次医療圏・構想区域・都道府県にまとめる共通処理。

集計単位（指標カードの output.units）ごとの地域の列は、どの単位でも area_code・area_name にそろえる。
二次医療圏と構想区域は reference/koso_kuiki.csv（令和7年度病床機能報告の構想区域マスタ）で市区町村（政令市は区）をまとめる。
"""

from __future__ import annotations

import pandas as pd

from . import codes, paths
from .jumin import UNITS


def koso_reference() -> pd.DataFrame:
    """reference/koso_kuiki.csv（市区町村・政令市の区 → 構想区域・二次医療圏）。"""
    return pd.read_csv(paths.REFERENCE / "koso_kuiki.csv", dtype=str)


def population_units(population: pd.DataFrame, sex: str = "total") -> pd.DataFrame:
    """人口表から、重複なく足し上げられる行（市区町村と政令市の区）だけを取り出す。"""
    p = population
    if "sex" in p.columns:
        p = p[p["sex"] == sex]
    if "level" in p.columns:
        p = p[p["level"].isin(UNITS)]
    return p


def to_koso(units: pd.DataFrame, value_cols: list[str], ref: pd.DataFrame | None = None) -> tuple[pd.DataFrame, list[str]]:
    """市区町村（政令市は区）単位の値を構想区域ごとに合計する。注記（対応しなかった行）も返す。"""
    ref = koso_reference() if ref is None else ref
    notes = []
    m = units.merge(
        ref[["municipality_code5", "pref_code", "koso_kuiki_code", "koso_kuiki_name"]],
        left_on="municipality_code", right_on="municipality_code5", how="left",
    )
    unmatched = m[m["koso_kuiki_code"].isna()]
    if len(unmatched):
        nonzero = unmatched[unmatched[value_cols].fillna(0).sum(axis=1) > 0]
        notes.append(
            f"構想区域の対応表にない市区町村 {len(unmatched)} 件（うち値が0でないもの {len(nonzero)} 件）は除外"
            + (f"：{', '.join(nonzero['municipality_code'].head(5))}" if len(nonzero) else "")
        )
    out = (
        m.dropna(subset=["koso_kuiki_code"])
        .groupby(["pref_code", "koso_kuiki_code", "koso_kuiki_name"], as_index=False)[value_cols]
        .sum()
    )
    return out, notes


# ---- 人口あたりの値（市区町村・構想区域） --------------------------------------
# 分子は「市区町村（政令市は区）ごとの件数」の表（列 code5 と件数の列）で受け取る。
# 政令市の区を市にまとめるか、構想区域にまとめるかは、ここで揃えて行う。

MUNICIPAL_LEVELS = ("municipality", "ward", "designated_city")


def safe_code5(value) -> str | None:
    """5桁・6桁のコードを5桁にする。読めないものは None。"""
    try:
        return codes.to_code5(value)
    except (TypeError, ValueError):
        return None


def municipality_population(
    population: pd.DataFrame, pop_col: str, ward_level: bool = False
) -> tuple[pd.DataFrame, list[str]]:
    """人口表から、市区町村ごとの人口を1行ずつ取り出す（列 code5・municipality_name・pop_col）。

    政令市は市単位にまとめる。市の合計行があればそれを使い、合計行がない市だけ区を足し上げる
    （homecare_offices_per_65plus と同じ扱い）。ward_level=True なら市の合計行を使わず区の行を使う。
    人口が0の行（北方領土の村など）は除く。
    """
    notes: list[str] = []
    p = population
    if "sex" in p.columns:
        p = p[p["sex"] == "total"]
    if "level" in p.columns:
        p = p[p["level"].isin(MUNICIPAL_LEVELS)]
    p = p[["municipality_code", "municipality_name", pop_col]].copy()
    p["code5"] = p["municipality_code"].map(safe_code5)
    p = p.dropna(subset=["code5"])
    p = p[~p["code5"].map(codes.is_prefecture_level)]
    # 古い年の人口の表の旧コード（市制施行前の町、浜松市の旧7区など）は、いまのコードにまとめる
    p["code5"], cur_notes = to_current(p["code5"])
    if cur_notes:
        notes += cur_notes
        p = p.groupby("code5", as_index=False, sort=False).agg(
            municipality_code=("municipality_code", "first"), municipality_name=("municipality_name", "first"),
            **{pop_col: (pop_col, "sum")})
        names = current_names()
        p["municipality_name"] = p["code5"].map(names).fillna(p["municipality_name"])
    is_ward = p["code5"].map(codes.is_designated_ward)
    is_city = p["code5"].isin(list(codes.designated_cities()))

    if ward_level:
        p = p[~is_city]
    else:
        cities_present = set(p.loc[is_city, "code5"])
        wards = p[is_ward].assign(city=lambda d: d["code5"].map(codes.ward_to_city))
        to_sum = wards[~wards["city"].isin(cities_present)]
        if len(to_sum):
            summed = (
                to_sum.groupby("city", as_index=False)[pop_col].sum()
                .rename(columns={"city": "code5"})
                .assign(municipality_name=lambda d: d["code5"].map(codes.designated_cities()))
            )
            notes.append(f"市の合計行がない政令市 {len(summed)} 市は区の人口を足し上げた")
            p = pd.concat([p[~is_ward], summed], ignore_index=True)
        else:
            p = p[~is_ward]

    zero = p[pop_col].fillna(0) == 0
    if zero.any():
        notes.append(f"{pop_col} が0の市区町村 {int(zero.sum())} 件（北方領土の村など）は除外")
        p = p[~zero]
    return p[["code5", "municipality_name", pop_col]].reset_index(drop=True), notes


def _rate(df: pd.DataFrame, num: str, den: str, scale: float, digits: int) -> pd.Series:
    d = df[den].astype("Float64")
    return (df[num].astype("Float64") / d.where(d > 0) * scale).round(digits)


def rate_by_municipality(
    counts: pd.DataFrame,
    population: pd.DataFrame,
    count_cols: list[str],
    pop_col: str,
    value_col: str,
    scale: float,
    digits: int,
    ward_level: bool = False,
) -> tuple[pd.DataFrame, list[str]]:
    """市区町村（政令市は区）ごとの件数を、市区町村（政令市は市）ごとの人口あたりの値にする。

    人口の表を基準に結合するので、件数が0の市区町村も0として残る。
    値は count_cols の先頭の列 ÷ pop_col × scale。
    """
    c = counts[["code5", *count_cols]].copy()
    # 件数の側の旧コード（浜松市の旧7区、市制施行前の町など）も、人口の側と同じ対応表でいまのコードにまとめる。
    # 読み替えないと、区のまま出すとき（ward_level）や旧コードの残るデータで、件数が人口と結びつかずに落ちる
    c["code5"], cur_notes = to_current(c["code5"])
    if not ward_level:
        c["code5"] = c["code5"].map(codes.ward_to_city)
    c = c.groupby("code5")[count_cols].sum()

    pop, notes = municipality_population(population, pop_col, ward_level=ward_level)
    notes += cur_notes
    res = pop.merge(c, left_on="code5", right_index=True, how="left")
    for col in count_cols:
        res[col] = res[col].fillna(0).astype("Int64")
    if unmatched := sorted(set(c.index) - set(pop["code5"])):
        n = int(c.loc[unmatched, count_cols[0]].sum())
        notes.append(
            f"人口の表にない市区町村コード {len(unmatched)} 件（件数 {n}）は結果に含まれない"
            "（市町村合併や時点のずれの可能性）"
        )
    res[value_col] = _rate(res, count_cols[0], pop_col, scale, digits)
    total = res[[count_cols[0], pop_col]].sum()
    notes.append(f"全国計 {total[count_cols[0]] / total[pop_col] * scale:.{digits}f}（{len(res)} 市区町村）")
    out = res.rename(columns={"code5": "municipality_code5"})[
        ["municipality_code5", "municipality_name", *count_cols, pop_col, value_col]
    ]
    return out.sort_values("municipality_code5").reset_index(drop=True), notes


def rate_by_koso(
    counts: pd.DataFrame,
    population: pd.DataFrame,
    count_cols: list[str],
    pop_col: str,
    value_col: str,
    scale: float,
    digits: int,
    ref: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, list[str]]:
    """市区町村（政令市は区）ごとの件数を、構想区域ごとの人口あたりの値にする。

    件数も人口も reference/koso_kuiki.csv で構想区域に合計する。件数が0の区域も0として残る。
    """
    ref = koso_reference() if ref is None else ref
    c = counts[["code5", *count_cols]].rename(columns={"code5": "municipality_code"})
    c = c.groupby("municipality_code", as_index=False)[count_cols].sum()
    num, notes = to_koso(c, count_cols, ref)
    pop, pop_notes = to_koso(population_units(population), [pop_col], ref)
    notes += [f"人口：{n}" for n in pop_notes]

    names = ref.drop_duplicates("koso_kuiki_code").set_index("koso_kuiki_code")
    res = pop.merge(num[["koso_kuiki_code", *count_cols]], on="koso_kuiki_code", how="outer")
    if (n := int(res[pop_col].isna().sum())):
        notes.append(f"人口が対応しない構想区域 {n} 件")
    res["koso_kuiki_name"] = res["koso_kuiki_name"].fillna(res["koso_kuiki_code"].map(names["koso_kuiki_name"]))
    res["pref_code"] = res["pref_code"].fillna(res["koso_kuiki_code"].str[:2])
    for col in count_cols:
        res[col] = res[col].fillna(0).astype("Int64")
    res[value_col] = _rate(res, count_cols[0], pop_col, scale, digits)
    total = res[[count_cols[0], pop_col]].sum()
    notes.append(f"全国計 {total[count_cols[0]] / total[pop_col] * scale:.{digits}f}（{len(res)} 構想区域）")
    out = res[["pref_code", "koso_kuiki_code", "koso_kuiki_name", *count_cols, pop_col, value_col]]
    return out.sort_values("koso_kuiki_code").reset_index(drop=True), notes


# ---- 集計単位ごとの値（output.units のある指標） ------------------------------------
# 市区町村（政令市は区）ごとの値を、指定の単位にまとめる。地域の列は area_code・area_name。

AREA_UNITS = ("municipality", "secondary_medical_area", "koso_kuiki", "prefecture")
UNIT_WORDS = {"municipality": "市区町村", "secondary_medical_area": "二次医療圏", "koso_kuiki": "構想区域",
              "prefecture": "都道府県", "facility": "医療機関"}
_REF_COLS = {"secondary_medical_area": ("secondary_area_code", "secondary_area_name"),
             "koso_kuiki": ("koso_kuiki_code", "koso_kuiki_name")}


def reported_area_mismatch(code5: pd.Series, reported: pd.Series, unit: str) -> int:
    """医療機関が報告した区域のコードが、所在地の市区町村から対応表で引いた区域と違う行の数。

    病床機能報告では、病床の指標は報告された区域、救急・手術の指標は所在地から引いた区域で地域にまとめる。
    2つが食い違う医療機関があると指標のあいだで地域の値が合わなくなるので、計算のたびに数えて注記に出す
    （令和7年度は病院 6,877・病棟 27,500 のどれも一致）。どちらかが欠損の行は数えない。
    """
    return int(mismatched(code5, reported, unit).sum())


def located_area(code5: pd.Series, unit: str) -> pd.Series:
    """所在地の市区町村コードから、対応表（reference/koso_kuiki.csv）で引いた構想区域・二次医療圏のコード（引けなければ欠損）。"""
    code, _ = _REF_COLS[unit]
    ref = koso_reference().drop_duplicates("municipality_code5").set_index("municipality_code5")[code]
    return to_current(code5.map(safe_code5))[0].map(ref).astype("string")


def mismatched(code5: pd.Series, reported: pd.Series, unit: str) -> pd.Series:
    """報告された区域のコードが、所在地から引いた区域と違う行（どちらかが欠損の行は False）。"""
    located, rep = located_area(code5, unit), reported.astype("string")
    return (rep.notna() & located.notna() & (rep != located)).fillna(False).astype(bool)


def area_names(unit: str, ref: pd.DataFrame | None = None) -> dict[str, str]:
    """二次医療圏・構想区域・都道府県のコード → 名前。"""
    if unit == "prefecture":
        return dict(codes.PREFECTURES)
    ref = koso_reference() if ref is None else ref
    code, name = _REF_COLS[unit]
    return ref.drop_duplicates(code).set_index(code)[name].to_dict()


def former_codes() -> dict[str, str]:
    """reference/municipality_mergers.csv の、古い市区町村（政令市の区）コード → いまのコード。"""
    m = pd.read_csv(paths.REFERENCE / "municipality_mergers.csv", dtype=str)
    return dict(zip(m["old_code5"], m["new_code5"], strict=True))


def current_names() -> dict[str, str]:
    """reference/municipality_mergers.csv の、読み替え先のいまのコード → いまの名前。"""
    m = pd.read_csv(paths.REFERENCE / "municipality_mergers.csv", dtype=str)
    return dict(zip(m["new_code5"], m["new_name"], strict=True))


def to_current(codes5: pd.Series) -> tuple[pd.Series, list[str]]:
    """古い市区町村コード（浜松市の旧7区など）を、reference/municipality_mergers.csv でいまのコードに読み替える。"""
    old = former_codes()
    hit = codes5.isin(list(old))
    notes = []
    if hit.any():
        found = sorted(codes5[hit].unique())
        notes.append(f"古い市区町村コード {int(hit.sum())} 件（{', '.join(found[:5])}）を reference/municipality_mergers.csv でいまのコードに読み替えた")
    return codes5.where(~hit, codes5.map(old)), notes


def to_unit(
    units: pd.DataFrame, value_cols: list[str], unit: str, ref: pd.DataFrame | None = None,
    code_col: str = "municipality_code",
) -> tuple[pd.DataFrame, list[str]]:
    """市区町村（政令市は区）ごとの値を、二次医療圏・構想区域・都道府県ごとに合計する（列 area_code・area_name）。"""
    u = units[[code_col, *value_cols]].copy()
    u[code_col], notes = to_current(u[code_col])
    if unit == "prefecture":
        u["area_code"] = u[code_col].str[:2]
        u = u[u["area_code"].isin(list(codes.PREFECTURES))]
    else:
        ref = koso_reference() if ref is None else ref
        code, _ = _REF_COLS[unit]
        m = u.merge(ref[["municipality_code5", code]], left_on=code_col, right_on="municipality_code5", how="left")
        unmatched = m[m[code].isna()]
        if len(unmatched):
            nonzero = unmatched[unmatched[value_cols].fillna(0).sum(axis=1) > 0]
            notes.append(
                f"{UNIT_WORDS[unit]}の対応表にない市区町村 {len(unmatched)} 件（うち値が0でないもの {len(nonzero)} 件）は除外"
                + (f"：{', '.join(nonzero[code_col].head(5))}" if len(nonzero) else "")
            )
        u = m.dropna(subset=[code]).rename(columns={code: "area_code"})
    out = u.groupby("area_code", as_index=False)[value_cols].sum()
    out.insert(1, "area_name", out["area_code"].map(area_names(unit, ref)))
    return out, notes


def _largest_remainder(total: float, shares: pd.Series) -> list:
    """整数 total を shares（合計1）で整数に分ける（最大剰余法。合計は total のまま）。整数でない値は比で分ける。"""
    if pd.isna(total):
        return [pd.NA] * len(shares)
    raw = shares.to_numpy(dtype=float) * float(total)
    if float(total) != round(float(total)):
        return list(raw)
    base = [int(x // 1) for x in raw]
    rest = int(round(float(total))) - sum(base)
    order = sorted(range(len(raw)), key=lambda i: (-(raw[i] - base[i]), i))
    for i in order[:rest]:
        base[i] += 1
    return base


def split_cities_to_wards(
    counts: pd.DataFrame, population: pd.DataFrame, cols: list[str], weight_col: str, code_col: str = "code5",
) -> tuple[pd.DataFrame, list[str]]:
    """政令市のコードの行の値を、区の weight_col（人口）の割合で区に配る（件数は整数のまま、合計は市の値のまま）。

    市の合計しか公表されていないデータ（在宅医療にかかる地域別データ集など）を、区で対応する構想区域・二次医療圏に
    まとめるために使う。区の人口が分からない市はそのまま残す（構想区域の対応表にないので、地域の値から外れる）。
    """
    p = population_units(population)
    p = p.assign(code=p["municipality_code"].map(safe_code5)).dropna(subset=["code"])
    wards = p[p["code"].map(codes.is_designated_ward)].assign(city=lambda d: d["code"].map(codes.ward_to_city))
    is_city = counts[code_col].isin(list(codes.designated_cities()))
    parts, split, kept = [counts[~is_city]], [], []
    for _, row in counts[is_city].iterrows():
        w = wards[wards["city"] == row[code_col]]
        weight = w[weight_col].astype(float)
        if w.empty or weight.sum() <= 0:
            parts.append(row.to_frame().T)
            kept.append(row[code_col])
            continue
        share = weight / weight.sum()
        new = pd.DataFrame({code_col: w["code"].to_numpy()})
        for c in cols:
            new[c] = _largest_remainder(row[c], share)
        parts.append(new)
        split.append(row[code_col])
    out = pd.concat(parts, ignore_index=True)
    for c in cols:
        out[c] = pd.to_numeric(out[c])
    notes = []
    if split:
        notes.append(f"政令市 {len(split)} 市の値を、区の {weight_col} の割合で区に配った")
    if kept:
        notes.append(f"区の人口が分からない政令市 {len(kept)} 市（{', '.join(kept)}）は区に配っていない")
    return out, notes


def rate_by_unit(
    counts: pd.DataFrame,
    population: pd.DataFrame,
    count_cols: list[str],
    pop_col: str,
    value_col: str,
    scale: float,
    digits: int,
    unit: str,
    ward_level: bool = False,
    ref: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, list[str]]:
    """市区町村（政令市は区）ごとの件数を、指定の単位ごとの人口あたりの値にする。

    列は area_code・area_name・count_cols・pop_col・value_col。件数が0の地域も0として残る。
    市区町村の単位は rate_by_municipality と同じ（政令市は市にまとめる。ward_level=True なら区のまま）。
    """
    if unit == "municipality":
        res, notes = rate_by_municipality(counts, population, count_cols, pop_col, value_col, scale, digits, ward_level)
        return res.rename(columns={"municipality_code5": "area_code", "municipality_name": "area_name"}), notes
    if unit not in AREA_UNITS:
        raise ValueError(f"集計単位 {unit!r} には対応していません（{', '.join(AREA_UNITS)}）")
    c = counts[["code5", *count_cols]].rename(columns={"code5": "municipality_code"})
    c = c.groupby("municipality_code", as_index=False)[count_cols].sum()
    num, notes = to_unit(c, count_cols, unit, ref)
    pop, pop_notes = to_unit(population_units(population), [pop_col], unit, ref)
    notes += [f"人口：{n}" for n in pop_notes]
    res = pop.merge(num.drop(columns="area_name"), on="area_code", how="outer")
    if (n := int(res[pop_col].isna().sum())):
        notes.append(f"人口が対応しない{UNIT_WORDS[unit]} {n} 件")
    res["area_name"] = res["area_name"].fillna(res["area_code"].map(area_names(unit, ref)))
    for col in count_cols:
        res[col] = res[col].fillna(0).astype("Int64")
    res[value_col] = _rate(res, count_cols[0], pop_col, scale, digits)
    total = res[[count_cols[0], pop_col]].sum()
    notes.append(f"全国計 {total[count_cols[0]] / total[pop_col] * scale:.{digits}f}（{len(res)} {UNIT_WORDS[unit]}）")
    out = res[["area_code", "area_name", *count_cols, pop_col, value_col]]
    return out.sort_values("area_code").reset_index(drop=True), notes
