"""病院の救急・手術の実績（病床機能報告 令和7年度。実績は令和6年4月〜令和7年3月の1年間）の共通処理。

指標「救急車の受入件数」「全身麻酔の手術件数」「夜間・休日の救急受診」が使う。どれも病院だけを数える（有床診療所は除く）。

- 救急車の受入件数・夜間・時間外と休日の受診延べ数（うち診察後直ちに入院）：様式1 施設票の年間の値（f155・f129・f103・f142・f116）。
  年間の値には秘匿がない（月別の値には秘匿がある）。夜間・時間外は休日を除く（報告マニュアル）ので、2つを足せる
- 全身麻酔の手術件数・手術総数：様式2 病棟票の年間合計（m101・m088。秘匿なし）を病院ごとに足す。
  様式2 に行のない病院は欠損（0 にしない）
- 緊急手術の件数の目安：様式2 の手術の休日加算1及び2・時間外加算1及び2・深夜加算1及び2（m158〜m160）の算定件数の合計（emergency_surgeries）
- 救急の告示・認定：施設票の三次救急医療施設・二次救急医療施設・救急告示病院の有無（f100〜f102）
- 急性期病院A・B基準（実績）の目安：令和8年度診療報酬改定の急性期病院A・B一般入院料の実績要件のうち、
  救急搬送件数と全身麻酔の手術件数の基準を、病床機能報告の救急車の受入件数と全身麻酔の手術件数に当てはめたもの（届出ではない）

地域（市区町村・二次医療圏・構想区域・都道府県）へのまとめ方は、病院の所在地の市区町村コードを
reference/koso_kuiki.csv（chiiki_od.areas）でまとめる（人口の分母と同じ対応表）。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import areas, codes, inputs, paths

FACILITY = "bed_function_report_r7_facility"
FORM2 = "bed_function_report_r7_form2_annual"
WARD = "bed_function_report_r7_ward"
POPULATION = "population_jumin_r7"  # 実績の期間（令和6年4月〜令和7年3月）のなかほどに近い令和7年1月1日
SAMPLE = "acute_care_hospital_sample.csv"

# 施設票・様式2 の列 → この処理での名前
FACILITY_VALUES = {"f155": "ambulance", "f129": "night_visits", "f103": "holiday_visits",
                   "f142": "night_admitted", "f116": "holiday_admitted"}
FORM2_VALUES = {"m101": "ga_surgeries", "m088": "surgeries",
                "m158": "surgery_holiday", "m159": "surgery_overtime", "m160": "surgery_night"}
# 緊急手術の件数の目安：手術の休日加算・時間外加算・深夜加算（それぞれ1及び2）の算定件数の合計
EMERGENCY_PARTS = ["surgery_holiday", "surgery_overtime", "surgery_night"]
DESIGNATIONS = {"f100": "三次", "f101": "二次", "f102": "告示"}

# 急性期病院A・B一般入院料の実績要件（令和8年度診療報酬改定）。救急搬送件数・全身麻酔の手術件数は年間
A_AMBULANCE, A_GA = 2000, 1200
B1_AMBULANCE = 1500
B2_AMBULANCE, B2_GA = 500, 500
B3_POPULATION, B3_AMBULANCE = 200_000, 1000
# 離島からなる二次医療圏（令和7年度の構想区域マスタのコード）
ISLAND_AREAS = {"1313": "島しょ", "1507": "佐渡", "3207": "隠岐", "3702": "小豆", "4206": "五島", "4207": "上五島",
                "4208": "壱岐", "4209": "対馬", "4611": "熊毛", "4612": "奄美", "4704": "宮古", "4705": "八重山"}
AB_RULE = (
    "A：救急車の受入件数 2,000件以上かつ全身麻酔の手術件数 1,200件以上。"
    "B（Aに当たらない病院）：b1 救急車 1,500件以上、b2 救急車 500件以上かつ全身麻酔 500件以上、"
    "b3 人口20万人未満の二次医療圏で救急車の受入件数が最も多く1,000件以上、b4 離島からなる二次医療圏で救急車の受入件数が最も多い"
)
AB_NOTE = (
    "急性期病院A・B基準（実績）の目安は、令和8年度診療報酬改定の急性期病院A・B一般入院料の実績要件のうち、救急搬送件数と全身麻酔の手術件数の基準を"
    "病床機能報告（令和6年度の実績）に当てはめたもの。届出の区分ではない。夜間（22時〜翌8時）の救急搬送が1割以上という要件と、"
    "看護配置などの要件は見ていない。救急搬送件数の代わりに救急車の受入件数を使った"
)


def load_hospitals(sample: bool = False) -> pd.DataFrame:
    """病院ごとの実績の表（1行1病院）。

    列：od_facility_code・facility_name・pref_code・code5（所在地の市区町村、政令市は区。古いコードは読み替え済み）・
    municipality_name・secondary_area_name・koso_kuiki_code・koso_kuiki_name（医療機関が報告したもの）・medical_code_ika・
    designation（三次・二次・告示）・FACILITY_VALUES と FORM2_VALUES の値・emergency_surgeries（緊急手術の件数の目安）
    """
    if sample:
        h = pd.read_csv(paths.FIXTURES / SAMPLE, dtype={"od_facility_code": str, "pref_code": str, "code5": str,
                                                         "koso_kuiki_code": str, "medical_code_ika": str})
        h["designation"] = h["designation"].fillna("")
        for c in [*FACILITY_VALUES.values(), *FORM2_VALUES.values()]:
            h[c] = h[c].astype("Float64")
        h["emergency_surgeries"] = h[EMERGENCY_PARTS].sum(axis=1, min_count=1).astype("Float64")
        return h
    info = ["od_facility_code", "pref_code", "secondary_area_code", "secondary_area_name", "koso_kuiki_code",
            "koso_kuiki_name", "municipality_code", "municipality_name", "medical_code_ika"]
    f = pd.read_parquet(paths.PROCESSED / f"{FACILITY}.parquet", columns=[*info, *DESIGNATIONS, *FACILITY_VALUES])
    f = f.rename(columns=FACILITY_VALUES)
    for c in [*info, *DESIGNATIONS]:
        f[c] = f[c].astype("string").astype(object)
    if f["od_facility_code"].duplicated().any():
        raise ValueError("施設票に同じ医療機関が2行以上あります")
    f["designation"] = f[list(DESIGNATIONS)].apply(
        lambda r: "・".join(w for c, w in DESIGNATIONS.items() if r[c] == "有り"), axis=1)
    m = pd.read_parquet(paths.PROCESSED / f"{FORM2}.parquet", columns=["od_facility_code", *FORM2_VALUES])
    m["od_facility_code"] = m["od_facility_code"].astype("string").astype(object)
    m = m[m["od_facility_code"].isin(set(f["od_facility_code"]))]
    g = m.groupby("od_facility_code")[list(FORM2_VALUES)].sum(min_count=1).rename(columns=FORM2_VALUES)
    names = pd.read_parquet(paths.PROCESSED / f"{WARD}.parquet", columns=["od_facility_code", "facility_name"])
    names = names.astype("string").astype(object).drop_duplicates("od_facility_code").set_index("od_facility_code")["facility_name"]
    h = f.merge(g, left_on="od_facility_code", right_index=True, how="left")
    h["facility_name"] = h["od_facility_code"].map(names)
    code5 = h["municipality_code"].map(areas.safe_code5)
    h["code5"], _ = areas.to_current(code5)
    for c in [*FACILITY_VALUES.values(), *FORM2_VALUES.values()]:
        h[c] = pd.to_numeric(h[c]).astype("Float64")
    h["emergency_surgeries"] = h[EMERGENCY_PARTS].sum(axis=1, min_count=1).astype("Float64")
    keep = ["od_facility_code", "facility_name", "pref_code", "code5", "municipality_name", "secondary_area_name",
            "koso_kuiki_code", "koso_kuiki_name", "medical_code_ika", "designation",
            *FACILITY_VALUES.values(), *FORM2_VALUES.values(), "emergency_surgeries"]
    return h[keep].sort_values("od_facility_code").reset_index(drop=True)


def area_key(h: pd.DataFrame, unit: str, ward_level: bool = False) -> pd.Series:
    """病院の所在地から、集計単位の地域コード（人口の分母と同じ対応表）。対応しない病院は欠損。"""
    if unit == "municipality":
        return h["code5"] if ward_level else h["code5"].map(lambda c: codes.ward_to_city(c) if isinstance(c, str) else None)
    if unit == "prefecture":
        return h["code5"].str[:2]
    code, _ = areas._REF_COLS[unit]
    ref = areas.koso_reference().set_index("municipality_code5")[code]
    return h["code5"].map(ref)


def acute_ab(h: pd.DataFrame, population: pd.DataFrame) -> tuple[pd.Series, list[str]]:
    """急性期病院A・B基準（実績）の目安（「A」「B（b1・b2）」など。当たらなければ空、全身麻酔の手術件数がなく決められなければ「判定できない」）。"""
    amb = h["ambulance"].astype("Float64")
    ga = h["ga_surgeries"].astype("Float64")
    sec = area_key(h, "secondary_medical_area")
    pop, _ = areas.to_unit(areas.population_units(population), ["pop_total"], "secondary_medical_area")
    pop = pop.set_index("area_code")["pop_total"]
    top = amb.groupby(sec).transform("max")
    is_top = (amb == top) & (amb > 0)
    a = (amb >= A_AMBULANCE) & (ga >= A_GA)
    b = {
        "b1": amb >= B1_AMBULANCE,
        "b2": (amb >= B2_AMBULANCE) & (ga >= B2_GA),
        "b3": (sec.map(pop) < B3_POPULATION) & is_top & (amb >= B3_AMBULANCE),
        "b4": sec.isin(list(ISLAND_AREAS)) & is_top,
    }
    a = a.fillna(False).astype(bool)
    b = {k: v.fillna(False).astype(bool) for k, v in b.items()}
    hits = pd.DataFrame(b)
    label = hits.apply(lambda r: "・".join(k for k in b if r[k]), axis=1)
    out = pd.Series("", index=h.index, dtype=object)
    out[label != ""] = "B（" + label[label != ""] + "）"
    out[a] = "A"
    unknown = (out == "") & ga.isna() & (amb.fillna(0) >= B2_AMBULANCE)
    out[unknown] = "判定できない（全身麻酔の手術件数がない）"
    notes = [AB_NOTE]
    na = int(ga.isna().sum())
    if na:
        notes.append(f"様式2 に行がなく全身麻酔の手術件数が分からない病院 {na}（A と b2 は当たらないとして扱った）")
    return out, notes


def concentration(h: pd.DataFrame, value: str, unit: str, ward_level: bool = False) -> pd.DataFrame:
    """地域ごとの、件数のある病院の数・最も多い病院の割合・8割に届く病院の数。"""
    key = area_key(h, unit, ward_level)
    v = h[value].astype("Float64").fillna(0).astype(float)
    d = pd.DataFrame({"area_code": key, "v": v}).dropna(subset=["area_code"])
    rows = []
    for code, g in d.groupby("area_code"):
        x = np.sort(g["v"].to_numpy())[::-1]
        tot = x.sum()
        if tot > 0:
            n80 = int(np.searchsorted(np.cumsum(x), 0.8 * tot - 1e-9) + 1)
            rows.append((code, int((x > 0).sum()), round(x[0] / tot * 100, 1), n80))
        else:
            rows.append((code, 0, np.nan, pd.NA))
    out = pd.DataFrame(rows, columns=["area_code", "hospitals_with", "top_share_pct", "hospitals_80pct"])
    out["hospitals_with"] = out["hospitals_with"].astype("Int64")
    out["top_share_pct"] = out["top_share_pct"].astype("Float64")
    out["hospitals_80pct"] = out["hospitals_80pct"].astype("Int64")
    return out


def region_table(h: pd.DataFrame, population: pd.DataFrame, counts: list[str], rate_col: str, unit: str,
                 ward_level: bool = False, ab: pd.Series | None = None) -> tuple[pd.DataFrame, list[str]]:
    """地域ごとの件数（counts。先頭が分子）と人口10万人あたり、集まり方の列。ab を渡すと A・B基準（実績）の目安の病院の数も。"""
    c = h[["code5", *counts]].copy()
    for col in counts:
        c[col] = c[col].astype("Float64").fillna(0).round().astype("Int64")
    res, notes = areas.rate_by_unit(c.dropna(subset=["code5"]), population, counts, "pop_total", rate_col, 100_000, 1,
                                    unit, ward_level=ward_level)
    res = res.merge(concentration(h, counts[0], unit, ward_level), on="area_code", how="left")
    res["hospitals_with"] = res["hospitals_with"].fillna(0).astype("Int64")
    if ab is not None:
        key = area_key(h, unit, ward_level)
        cnt = pd.DataFrame({"area_code": key, "a": ab.eq("A"), "b": ab.str.startswith("B")}).groupby("area_code").sum()
        res["hospitals_acute_a"] = res["area_code"].map(cnt["a"]).fillna(0).astype("Int64")
        res["hospitals_acute_b"] = res["area_code"].map(cnt["b"]).fillna(0).astype("Int64")
    if (n := int(h["code5"].isna().sum())):
        notes.append(f"所在地の市区町村コードが読めない病院 {n} は地域の値に入れていない")
    return res, notes


def facility_table(h: pd.DataFrame, value: str, extra: list[str], ab: pd.Series | None = None) -> pd.DataFrame:
    """医療機関ごとの行（area_code は「都道府県コード-オープンデータ医療機関コード」）。構想区域の中の割合と順位を付ける。"""
    t = h.copy()
    t["area_code"] = t["pref_code"] + "-" + t["od_facility_code"]
    t["area_name"] = t["facility_name"]
    v = t[value].astype("Float64")
    tot = v.fillna(0).groupby(t["koso_kuiki_code"]).transform("sum")
    t["koso_share_pct"] = (v / tot.where(tot > 0) * 100).round(1)
    t["koso_rank"] = v.where(v > 0).groupby(t["koso_kuiki_code"]).rank(method="min", ascending=False).astype("Int64")
    if ab is not None:
        t["acute_ab"] = ab
    cols = ["area_code", "area_name", "od_facility_code", "medical_code_ika", "secondary_area_name", "koso_kuiki_name",
            "municipality_name", "designation", "koso_rank", "koso_share_pct", *([] if ab is None else ["acute_ab"]), value, *extra]
    return t[cols].sort_values("area_code").reset_index(drop=True)


def ratio(df: pd.DataFrame, num: str, den: str, scale: float, digits: int) -> pd.Series:
    """件数どうしの比（分母が0なら欠損）。"""
    d = df[den].astype("Float64")
    return (df[num].astype("Float64") / d.where(d > 0) * scale).round(digits)


def load_population(sample: bool = False) -> pd.DataFrame:
    return inputs.population(POPULATION, sample=sample)


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"hospitals": load_hospitals(sample=sample), "population": load_population(sample=sample)}


def build(hospitals: pd.DataFrame, population: pd.DataFrame, unit: str, ward_level: bool, counts: list[str], rate_col: str,
          facility_extra: list[str] | None = None, with_ab: bool = False) -> tuple[pd.DataFrame, list[str]]:
    """指標の表（地域：件数・人口・人口10万人あたり・集まり方、医療機関：件数・区域の中の割合と順位など）。

    counts の先頭が分子。医療機関の単位では人口と人口あたりの値は欠損（その単位には値の種類「実数」だけを出す）。
    """
    h = hospitals
    ab, notes = acute_ab(h, population) if with_ab else (None, [])
    if unit == "facility":
        t = facility_table(h, counts[0], [*counts[1:], *(facility_extra or [])], ab)
        for c in [*counts, *(facility_extra or [])]:
            t[c] = t[c].astype("Float64").round().astype("Int64")
        t["pop_total"] = pd.array([pd.NA] * len(t), dtype="Int64")
        t[rate_col] = pd.array([pd.NA] * len(t), dtype="Float64")
        notes = [f"病院 {len(t):,}（有床診療所は含めない）。区域の中の割合と順位は、医療機関が報告した構想区域の中で比べたもの", *notes]
        return t, notes
    t, n = region_table(h, population, counts, rate_col, unit, ward_level, ab)
    notes = [*n, "病院だけ（有床診療所は含めない）", *notes]
    if unit == "koso_kuiki" and (miss := areas.reported_area_mismatch(h["code5"], h["koso_kuiki_code"], unit)):
        notes.append(f"医療機関が報告した構想区域が、所在地の市区町村から引いた構想区域と違う病院 {miss}"
                     "（地域の値は所在地で集計した。医療機関の単位の「区域の中の割合と順位」は報告された区域の中で比べている）")
    return t, notes
