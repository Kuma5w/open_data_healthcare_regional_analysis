"""需要で調整した分母（年齢調整・2040年の需要）・可住地面積・地域類型の共通処理と、その元データのパーサー。

値の種類（指標カードの output.measures）のうち、次の3つの列を作る（add_measures）。

  年齢調整（adjusted）     分子 ÷ 需要人口 × scale
                           需要人口 = 期待数 × （全国の分母の人口 ÷ 全国の期待数）
                           期待数 = Σ（全国の性・年齢階級別の受療率（介護は受給率）× 地域の性・年齢階級別人口）
                           医師偏在指標の「人口 × 標準化受療率比」と同じ間接法。全国の値は、人口あたりの値と同じになる。
  2040年の需要（future）   分子 ÷ （需要人口 × 2040年の需要の伸び）× scale
                           需要の伸び = 2040年の期待数 ÷ 2025年の期待数（どちらも社人研の推計人口で計算する）。
                           いまの施設・病床の数を、2040年の需要に対して見る。
  可住地面積（area）       分子 ÷ 可住地面積（km²）× 100（可住地面積100km²あたり）

受療率・受給率の重み（WEIGHT_NOTES のキー）は全国の値で、性・年齢階級（患者調査は10歳階級、介護は5歳階級）別に使う。
分母が65歳以上・75歳以上の人口の指標は、その年齢以上の階級だけで期待数を計算する（min_age）。

地域類型（area_types）は、新たな地域医療構想等に関する検討会の資料の区分（大都市型：人口100万人以上又は人口密度2,000人/km²以上、
地方都市型：人口20万人以上又は人口10〜20万人かつ人口密度200人/km²以上、それ以外は人口の少ない地域）を、
住民基本台帳人口と総面積で二次医療圏・構想区域ごとに当てはめたもの（国の区分と時点・人口の出典が違う）。
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from . import areas, codes, paths

# ---- 患者調査 受療率（都道府県編 第40表） ----------------------------------------------------

PS_AGES = ["00_04", "05_14", "15_24", "25_34", "35_44", "45_54", "55_64", "65_74", "75_84", "85plus"]
_PS_HEAD = ["total", *PS_AGES, "65plus_r", "70plus_r", "75plus_r"]
PS_SEX = ("total", "male", "female")


def _num(s) -> float | None:
    s = unicodedata.normalize("NFKC", str(s)).strip().replace(",", "")
    if s == "-":
        return 0.0
    if s in ("", "…", "・", "...", "x", "X"):
        return None
    return float(s)


def parse_patient_survey_table(path: Path, setting: str, encoding: str = "cp932") -> tuple[pd.DataFrame, str]:
    """受療率（人口10万対），性・年齢階級（10歳）×傷病大分類×都道府県別 の CSV を縦長の表にする。

    列：region（全国・都道府県名）、category（傷病名。行頭の全角空白は除く）、level（0＝総数・大分類、1＝中分類）、
        setting（inpatient・outpatient）、sex（total・male・female）、age（total と PS_AGES）、rate（人口10万対）
    """
    lines = Path(path).read_bytes().decode(encoding).splitlines()
    title = lines[1].split(",")[-1] if len(lines) > 1 else ""
    head = next(i for i, ln in enumerate(lines) if ln.startswith(",総数,０～４歳"))
    labels = [unicodedata.normalize("NFKC", x).strip() for x in lines[head].split(",")[1:]]
    if len(labels) != 42 or labels[0] != "総数" or labels[14] != "総数":
        raise ValueError(f"{path.name}: 表頭（性・年齢階級）の並びが想定と違います: {labels[:15]}")
    out, region = [], None
    for line in lines[head + 1 :]:
        cells = line.split(",")
        key = cells[0]
        if len(cells) == 1 or not any(c.strip() for c in cells[1:]):
            region = key.strip() or region
            continue
        if region is None or not key.strip():
            continue
        level = 1 if key.startswith("　") else 0
        cat = key.strip("　 ")
        for si, sex in enumerate(PS_SEX):
            block = cells[1 + si * 14 : 1 + (si + 1) * 14]
            for name, v in zip(_PS_HEAD, block, strict=True):
                if not name.endswith("_r"):
                    out.append((region, cat, level, setting, sex, name, _num(v)))
    df = pd.DataFrame(out, columns=["region", "category", "level", "setting", "sex", "age", "rate"])
    return df, title


def parse_patient_survey(ds: dict):
    from .fetch import raw_path

    frames, titles = [], {}
    for fs in ds["files"]:
        df, titles[fs["key"]] = parse_patient_survey_table(raw_path(ds["id"], fs), fs["key"], fs.get("encoding", "cp932"))
        frames.append(df)
    df = pd.concat(frames, ignore_index=True)
    df["level"] = df["level"].astype("Int64")
    nat = df[(df.region == "全国") & (df.category == "総数") & (df.sex == "total") & (df.age == "total")]
    report = {
        "titles": titles,
        "regions": int(df["region"].nunique()),
        "categories": int(df["category"].nunique()),
        "national_total": {r.setting: r.rate for r in nat.itertuples()},
        "missing_rates": int(df["rate"].isna().sum()),
    }
    print(f"  地域 {report['regions']}、傷病 {report['categories']}、全国の受療率（総数）{report['national_total']}")
    return df, report


# ---- 介護給付費等実態統計 月報第3表（受給者数，性・年齢階級別） --------------------------------

LTC_AGES = ["40_64", "65_69", "70_74", "75_79", "80_84", "85_89", "90_94", "95plus"]
_LTC_LABEL = {"40～64歳": "40_64", "65～69": "65_69", "70～74": "70_74", "75～79": "75_79", "80～84": "80_84",
              "85～89": "85_89", "90～94": "90_94", "95歳以上": "95plus", "計": "total"}
_LTC_SEX = {"受給者総数": "total", "男": "male", "女": "female"}
_LTC_LEVELS = ["recipients", "support1", "support2", "care1", "care2", "care3", "care4", "care5"]


def parse_ltc_recipients(ds: dict):
    """受給者数（表は千人単位。人に直す），要介護（要支援）状態区分・性・年齢階級別。列：sex、age、recipients と区分別の人数。"""
    from .fetch import raw_path

    fs = ds["files"][0]
    text = raw_path(ds["id"], fs).read_bytes().decode(fs.get("encoding", "cp932"))
    lines = [ln.split(",") for ln in text.splitlines()]
    title = " ".join(x for x in lines[0] if x) + " " + lines[1][0]
    if "受給者数" not in title or "千人" not in lines[3]:
        raise ValueError(f"想定と違う表です（受給者数・千人の表を想定）: {title}")
    rows = []
    for c in lines:
        if len(c) >= 10 and c[0] in _LTC_SEX and c[1] in _LTC_LABEL:
            vals = [round(float(x) * 1000) for x in c[2:10]]
            rows.append({"sex": _LTC_SEX[c[0]], "age": _LTC_LABEL[c[1]], **dict(zip(_LTC_LEVELS, vals, strict=True))})
    df = pd.DataFrame(rows)
    if len(df) != 27:
        raise ValueError(f"受給者数の行が {len(df)} 行あります（性3 × 年齢階級9 を想定）")
    for c in _LTC_LEVELS:
        df[c] = df[c].astype("Int64")
    tot = int(df[(df.sex == "total") & (df.age == "total")]["recipients"].iat[0])
    report = {"title": title, "rows": len(df), "recipients_total": tot}
    print(f"  {title}：受給者 {tot:,}人")
    return df, report


# ---- 統計でみる市区町村のすがた（B 自然環境） -------------------------------------------------

def parse_municipal_base(ds: dict):
    """総面積（B1101）・可住地面積（B1103）の市区町村の行。

    列：code5、name、level（municipality・ward・designated_city・aggregate）、total_area_km2、habitable_area_km2、year。
    政令市は市と区の両方の行がある。aggregate は東京都の特別区部の合計（13100）。都道府県の行は除く。
    """
    import python_calamine as pc

    from .fetch import raw_path

    fs = ds["files"][0]
    rows = pc.CalamineWorkbook.from_path(str(raw_path(ds["id"], fs))).get_sheet_by_index(0).to_python()
    hi = next(i for i, r in enumerate(rows) if "B1103" in [str(x).strip() for x in r])
    ci = {str(x).strip(): i for i, x in enumerate(rows[hi])}
    year = str(rows[hi + 2][ci["B1103"]]).replace(".0", "")
    cities = codes.designated_cities()
    out = []
    for r in rows[hi + 3 :]:
        code = str(r[7]).strip()
        if not re.fullmatch(r"\d{5}", code):
            continue
        name = unicodedata.normalize("NFKC", str(r[8])).strip()
        level = ("designated_city" if code in cities else "ward" if codes.is_designated_ward(code)
                 else "aggregate" if code == "13100" else "municipality")
        out.append({"code5": code, "name": name, "level": level,
                    "total_area_km2": _num(r[ci["B1101"]]), "habitable_area_km2": _num(r[ci["B1103"]])})
    df = pd.DataFrame(out)
    df["year"] = year
    report = {"year": year, "rows": len(df), "levels": df["level"].value_counts().to_dict(),
              "habitable_missing": sorted(df.loc[df["habitable_area_km2"].isna(), "code5"])}
    print(f"  {year}年：{len(df):,}行 {report['levels']}、可住地面積のない行 {report['habitable_missing']}")
    return df, report


# ---- 社人研 日本の地域別将来推計人口（令和5年推計） ---------------------------------------------

IPSS_AGES = ["00_04", "05_09", "10_14", "15_19", "20_24", "25_29", "30_34", "35_39", "40_44", "45_49", "50_54",
             "55_59", "60_64", "65_69", "70_74", "75_79", "80_84", "85_89", "90_94", "95plus"]
HAMADORI_CODE = "07999"
HAMADORI = {"07204": "いわき市", "07209": "相馬市", "07212": "南相馬市", "07541": "広野町", "07542": "楢葉町",
            "07543": "富岡町", "07544": "川内村", "07545": "大熊町", "07546": "双葉町", "07547": "浪江町",
            "07548": "葛尾村", "07561": "新地町", "07564": "飯舘村"}


def parse_ipss_projection(ds: dict):
    """男女・5歳階級別の将来推計人口（2020〜2050年）。

    列：code5、kind（a＝都道府県、0＝政令市の区と東京都の特別区、1＝政令市、2＝市、3＝町村、9＝福島県浜通り地域）、
        pref_name、name、year、sex（total・male・female）、pop_total、age_00_04 … age_95plus。
    """
    import python_calamine as pc

    from .fetch import raw_path

    fs = ds["files"][0]
    rows = pc.CalamineWorkbook.from_path(str(raw_path(ds["id"], fs))).get_sheet_by_index(0).to_python()
    if str(rows[3][0]) != "コード" or str(rows[4][25]).strip() != "95歳～" or str(rows[3][27]) != "男":
        raise ValueError("推計人口の表頭（コード・95歳～・男）の位置が想定と違います")
    out = []
    for r in rows[5:]:
        if r[0] in ("", None):
            continue
        code = f"{int(float(r[0])):05d}"
        kind = str(r[1]).removesuffix(".0")
        year = int(str(r[4]).replace("年", ""))
        for si, sex in enumerate(PS_SEX):
            vals = r[5 + si * 22 : 5 + si * 22 + 21]
            out.append({"code5": code, "kind": kind, "pref_name": r[2], "name": r[3] or r[2], "year": year, "sex": sex,
                        "pop_total": vals[0], **{f"age_{a}": v for a, v in zip(IPSS_AGES, vals[1:], strict=True)}})
    df = pd.DataFrame(out)
    for c in ["pop_total", *[f"age_{a}" for a in IPSS_AGES]]:
        df[c] = pd.to_numeric(df[c]).round().astype("Int64")
    nat = df[(df.kind == "a") & (df.sex == "total")].groupby("year")["pop_total"].sum()
    report = {"rows": len(df), "kinds": df[(df.sex == "total") & (df.year == 2020)]["kind"].value_counts().to_dict(),
              "national": {int(k): int(v) for k, v in nat.items()}}
    print(f"  {len(df):,}行、全国（都道府県の合計）2020 {nat.get(2020, 0):,} → 2040 {nat.get(2040, 0):,}")
    return df, report


# ---- 指標スクリプトが使う共通処理 --------------------------------------------------------------

PATIENT_SURVEY = "patient_survey_r5_rates"
LTC_RECIPIENTS = "ltc_recipients_r8"
MUNICIPAL_BASE = "municipal_base_2026"
PROJECTION = "ipss_projection_r5"
BASE_YEAR, TARGET_YEAR = 2025, 2040
DATASETS = [PATIENT_SURVEY, LTC_RECIPIENTS, PROJECTION, MUNICIPAL_BASE]

DENTAL = ["う蝕", "歯肉炎及び歯周疾患", "その他の歯及び歯の支持組織の障害", "歯の補てつ"]
PSYCHIATRIC = "Ⅴ　精神及び行動の障害"
WEIGHT_NOTES = {
    "inpatient": "患者調査（令和5年）入院の受療率（傷病総数）",
    "outpatient_medical": "患者調査（令和5年）外来の受療率（傷病総数から、う蝕・歯肉炎及び歯周疾患・その他の歯及び歯の支持組織の障害・歯の補てつを除く）",
    "dental": "患者調査（令和5年）外来の受療率のうち、う蝕・歯肉炎及び歯周疾患・その他の歯及び歯の支持組織の障害・歯の補てつ",
    "psychiatric": "患者調査（令和5年）入院の受療率のうち、精神及び行動の障害",
    "ltc": "介護給付費等実態統計（令和8年7月審査分）の受給者数を住民基本台帳人口（令和8年1月1日）で割った受給率",
}

# 5歳階級（住基 age_00_04 … age_95_99・age_100plus、社人研 … age_95plus）→ 重みの年齢階級
PS_FROM5 = {"00_04": ["00_04"], "05_14": ["05_09", "10_14"], "15_24": ["15_19", "20_24"], "25_34": ["25_29", "30_34"],
            "35_44": ["35_39", "40_44"], "45_54": ["45_49", "50_54"], "55_64": ["55_59", "60_64"],
            "65_74": ["65_69", "70_74"], "75_84": ["75_79", "80_84"],
            "85plus": ["85_89", "90_94", "95_99", "100plus", "95plus"]}
LTC_FROM5 = {"40_64": ["40_44", "45_49", "50_54", "55_59", "60_64"], "65_69": ["65_69"], "70_74": ["70_74"],
             "75_79": ["75_79"], "80_84": ["80_84"], "85_89": ["85_89"], "90_94": ["90_94"],
             "95plus": ["95_99", "100plus", "95plus"]}
SAMPLES = {PATIENT_SURVEY: "patient_survey_rates_sample.csv", LTC_RECIPIENTS: "ltc_recipients_sample.csv",
           MUNICIPAL_BASE: "municipal_base_sample.csv", PROJECTION: "ipss_projection_sample.csv",
           "pop_age": "population_jumin_age_sample.csv"}


def _read_sample(key: str) -> pd.DataFrame:
    df = pd.read_csv(paths.FIXTURES / SAMPLES[key], dtype={"code5": str, "municipality_code": str, "kind": str},
                     encoding="utf-8-sig")
    return df


def load_inputs(population_dataset: str, sample: bool = False) -> dict[str, pd.DataFrame]:
    """年齢調整・2040年の需要・可住地面積に使う表（指標スクリプトの load_inputs に足す）。

    pop_age は、分母の人口と同じ住民基本台帳の、男女別・5歳階級別の人口（市区町村・政令市の区・全国の行）。
    """
    if sample:
        tables = {k: _read_sample(k) for k in DATASETS}
        pop_age = _read_sample("pop_age")
    else:
        tables = {k: pd.read_parquet(paths.PROCESSED / f"{k}.parquet") for k in DATASETS}
        p = pd.read_parquet(paths.PROCESSED / f"{population_dataset}.parquet")
        pop_age = p[p["sex"].isin(["male", "female"]) & p["level"].isin(["municipality", "ward", "national"])]
    return {"rates": tables[PATIENT_SURVEY], "ltc": tables[LTC_RECIPIENTS], "land": tables[MUNICIPAL_BASE],
            "projection": tables[PROJECTION], "pop_age": pop_age.reset_index(drop=True)}


def _lower(age: str) -> int:
    return int(re.match(r"(\d+)", age)[1])


def _grouped(pop: pd.DataFrame, mapping: dict[str, list[str]]) -> pd.DataFrame:
    """5歳階級の列を、重みの年齢階級の列にまとめる（ない列は無視する）。"""
    out = pd.DataFrame(index=pop.index)
    for g, parts in mapping.items():
        cols = [f"age_{p}" for p in parts if f"age_{p}" in pop.columns]
        out[g] = pop[cols].astype("Float64").fillna(0).sum(axis=1).astype(float)
    return out


def weights(kind: str, rates: pd.DataFrame, ltc: pd.DataFrame, pop_age: pd.DataFrame,
            min_age: int = 0) -> dict[str, dict[str, float]]:
    """性（male・female）→ 年齢階級 → 全国の率（人口1人あたり）。min_age より下の年齢階級は使わない。"""
    if kind == "ltc":
        nat = pop_age[pop_age["level"] == "national"]
        res = {}
        for sex in ("male", "female"):
            g = _grouped(nat[nat["sex"] == sex], LTC_FROM5).sum()
            rec = ltc[(ltc["sex"] == sex) & (ltc["age"] != "total")].set_index("age")["recipients"]
            res[sex] = {a: float(rec[a]) / float(g[a]) for a in LTC_AGES}
    else:
        nat = rates[(rates["region"] == "全国") & (rates["age"] != "total")]
        out_, in_ = nat[nat["setting"] == "outpatient"], nat[nat["setting"] == "inpatient"]
        if kind == "inpatient":
            t = in_[in_["category"] == "総数"].groupby(["sex", "age"])["rate"].sum()
        elif kind == "psychiatric":
            t = in_[in_["category"] == PSYCHIATRIC].groupby(["sex", "age"])["rate"].sum()
        elif kind == "dental":
            t = out_[out_["category"].isin(DENTAL)].groupby(["sex", "age"])["rate"].sum()
        elif kind == "outpatient_medical":
            total = out_[out_["category"] == "総数"].groupby(["sex", "age"])["rate"].sum()
            t = total - out_[out_["category"].isin(DENTAL)].groupby(["sex", "age"])["rate"].sum()
        else:
            raise ValueError(f"重み {kind!r} は登録されていません（{', '.join(WEIGHT_NOTES)}）")
        if t.empty or t.isna().any():
            raise ValueError(f"患者調査の表から重み {kind} を作れません（行がないか、値がない）")
        res = {sex: {a: float(t[(sex, a)]) / 100_000 for a in PS_AGES} for sex in ("male", "female")}
    return {sex: {a: r for a, r in w.items() if _lower(a) >= min_age} for sex, w in res.items()}


def expected(pop: pd.DataFrame, w: dict[str, dict[str, float]], kind: str) -> pd.Series:
    """地域（code5）ごとの期待数 Σ（率 × 性・年齢階級別人口）。pop は code5・sex（male・female）と5歳階級の列を持つ。"""
    mapping = LTC_FROM5 if kind == "ltc" else PS_FROM5
    parts = []
    for sex in ("male", "female"):
        p = pop[pop["sex"] == sex]
        g = _grouped(p, mapping)
        e = sum(g[a] * r for a, r in w[sex].items())
        parts.append(pd.Series(np.asarray(e, dtype=float), index=p["code5"].to_numpy()))
    return pd.concat(parts).groupby(level=0).sum()


def _unit_key(code5: pd.Series, unit: str, ward_level: bool) -> tuple[pd.Series, list[str]]:
    """市区町村（政令市は区）のコード → 集計単位の地域コード。対応しないものは NaN。"""
    if unit == "municipality":
        return (code5 if ward_level else code5.map(codes.ward_to_city)), []
    if unit == "prefecture":
        return code5.str[:2].where(code5.str[:2].isin(list(codes.PREFECTURES))), []
    ref = areas.koso_reference()
    col = {"secondary_medical_area": "secondary_area_code", "koso_kuiki": "koso_kuiki_code"}[unit]
    key = code5.map(ref.set_index("municipality_code5")[col])
    return key, []


def _land(land: pd.DataFrame, unit: str, ward_level: bool) -> tuple[pd.DataFrame, list[str]]:
    """集計単位ごとの可住地面積・総面積（列 area_code・habitable_km2・total_km2）。

    政令市の区に可住地面積がない市（浜松市の新しい区など）は、区がすべて同じ地域に入るときだけ、市の値を使う。
    """
    notes: list[str] = []
    unit_rows = land[land["level"].isin(["municipality", "ward"])].copy()
    unit_rows["code5"], n = areas.to_current(unit_rows["code5"])
    notes += n
    # いまの市区町村（政令市は区。reference/koso_kuiki.csv）だけを使う。北方領土の村などは除く
    unit_rows = unit_rows[unit_rows["code5"].isin(set(areas.koso_reference()["municipality_code5"]))]
    cities = land[land["level"] == "designated_city"].set_index("code5")
    use_city = []
    for city, row in cities.iterrows():
        wards = unit_rows[unit_rows["code5"].map(codes.ward_to_city) == city]
        if wards.empty or wards["habitable_area_km2"].notna().all():
            continue
        keys, _ = _unit_key(wards["code5"], unit, ward_level)
        if keys.nunique(dropna=False) == 1:
            use_city.append(city)
            unit_rows = unit_rows[~unit_rows.index.isin(wards.index)]
            unit_rows = pd.concat([unit_rows, pd.DataFrame([{
                "code5": wards["code5"].iat[0], "level": "ward",
                "total_area_km2": row["total_area_km2"], "habitable_area_km2": row["habitable_area_km2"]}])])
        else:
            notes.append(f"{row['name']}は区ごとの可住地面積がなく、区が複数の地域にまたがるため、可住地面積の値なし")
    if use_city:
        notes.append(f"区ごとの可住地面積がない政令市（{', '.join(cities.loc[use_city, 'name'])}）は市の値を使った")
    unit_rows["area_code"], _ = _unit_key(unit_rows["code5"], unit, ward_level)
    g = unit_rows.dropna(subset=["area_code"]).groupby("area_code")
    out = pd.DataFrame({
        "habitable_km2": g["habitable_area_km2"].sum(min_count=1),
        "total_km2": g["total_area_km2"].sum(min_count=1),
        "_missing": g["habitable_area_km2"].apply(lambda s: s.isna().any()),
    }).reset_index()
    out.loc[out["_missing"], "habitable_km2"] = np.nan
    return out.drop(columns="_missing"), notes


def _growth(projection: pd.DataFrame, w: dict, kind: str) -> tuple[pd.Series, list[str]]:
    """市区町村（政令市は区）ごとの需要の伸び（2040年の期待数 ÷ 2025年の期待数）。浜通り地域の13市町村には地域全体の伸びを使う。"""
    notes: list[str] = []
    pj = projection[projection["kind"].isin(["0", "2", "3", "9"]) & projection["sex"].isin(["male", "female"])
                    & projection["year"].isin([BASE_YEAR, TARGET_YEAR])].copy()
    pj["code5"], n = areas.to_current(pj["code5"])
    notes += [f"推計人口：{x}" for x in n]
    e = {y: expected(pj[pj["year"] == y], w, kind) for y in (BASE_YEAR, TARGET_YEAR)}
    g = (e[TARGET_YEAR] / e[BASE_YEAR]).rename("growth")
    if HAMADORI_CODE in g.index:
        g = pd.concat([g.drop(HAMADORI_CODE), pd.Series(g[HAMADORI_CODE], index=list(HAMADORI), name="growth")])
        notes.append(f"福島県の浜通り地域（{len(HAMADORI)}市町村）は社人研の推計が1地域にまとめられているため、"
                     f"13市町村に地域全体の需要の伸び（{g[next(iter(HAMADORI))]:.3f}）を当てた")
    return g, notes


def add_measures(
    res: pd.DataFrame,
    unit: str,
    population: pd.DataFrame,
    pop_col: str,
    numerator: str,
    scale: float,
    digits: int,
    weight: str,
    tables: dict[str, pd.DataFrame],
    prefix: str,
    min_age: int = 0,
    ward_level: bool = False,
) -> tuple[pd.DataFrame, list[str]]:
    """結果の表（列 area_code・numerator・pop_col）に、年齢調整・2040年の需要・可住地面積の列を足す。

    population は分母に使った住民基本台帳（男女計の行）。tables は load_inputs の表。
    足す列（prefix が "hospitals" のとき）：
      demand_ratio          需要の比（全国＝1。需要人口 ÷ 分母の人口）
      pop_adj               需要人口（年齢・性別の構成で調整した人口）
      hospitals_adj         年齢調整した値（分子 ÷ pop_adj × scale）
      demand_growth_2040    2040年の需要の伸び（2025年＝1）
      pop_2040_adj          2040年の需要人口（pop_adj × demand_growth_2040）
      hospitals_2040        2040年の需要あたりの値（分子 ÷ pop_2040_adj × scale）
      habitable_km2         可住地面積（km²）
      hospitals_per_100km2  可住地面積100km²あたりの値
    """
    notes: list[str] = []
    w = weights(weight, tables["rates"], tables["ltc"], tables["pop_age"], min_age)

    # いまの期待数と、全国の分母の人口に合わせる係数
    pa = tables["pop_age"]
    pa = pa[pa["level"].isin(["municipality", "ward"])].rename(columns={"municipality_code": "code5"})
    # 過去の年の人口の表を渡されたときの旧コード（浜松市の旧7区、市制施行前の町など）は、推計人口の側（_growth）と
    # 同じ対応表でいまのコードにまとめる。期待数は expected がコードごとに足す
    pa = pa.assign(code5=areas.to_current(pa["code5"])[0])
    e_now = expected(pa, w, weight).rename("e_now")
    base = areas.population_units(population)[["municipality_code", pop_col]].rename(columns={"municipality_code": "code5"})
    base = base[~base["code5"].map(codes.is_prefecture_level) & (base[pop_col].fillna(0) > 0)]
    cur, cur_notes = areas.to_current(base["code5"])
    if cur_notes:
        notes += [f"人口：{x}" for x in cur_notes]
        base = base.assign(code5=cur).groupby("code5", as_index=False, sort=False)[pop_col].sum()
    base = base.merge(e_now, left_on="code5", right_index=True, how="left")
    if (n := int(base["e_now"].isna().sum())):
        notes.append(f"男女・年齢別の人口がない市区町村 {n} 件は年齢調整・2040年の需要の値なし")
    ok = base["e_now"].notna()
    factor = float(base.loc[ok, pop_col].sum()) / float(base.loc[ok, "e_now"].sum())
    base["pop_adj"] = base["e_now"] * factor

    growth, n = _growth(tables["projection"], w, weight)
    notes += n
    base = base.merge(growth, left_on="code5", right_index=True, how="left")
    if (miss := base.loc[base["growth"].isna() & ok, "code5"].tolist()):
        notes.append(f"推計人口がない市区町村 {len(miss)} 件（{', '.join(miss[:5])}）は2040年の需要の値なし")
    base["pop_2040"] = base["pop_adj"] * base["growth"]

    base["area_code"], _ = _unit_key(base["code5"], unit, ward_level)
    g = base.dropna(subset=["area_code"]).groupby("area_code")
    agg = pd.DataFrame({"pop_adj": g["pop_adj"].sum(min_count=1), "pop_2040": g["pop_2040"].sum(min_count=1),
                        "_miss": g["pop_2040"].apply(lambda s: s.isna().any())})
    agg.loc[agg["_miss"], "pop_2040"] = np.nan
    land, n = _land(tables["land"], unit, ward_level)
    notes += [f"可住地面積：{x}" for x in n]

    out = res.merge(agg.drop(columns="_miss"), left_on="area_code", right_index=True, how="left")
    out = out.merge(land[["area_code", "habitable_km2"]], on="area_code", how="left")
    num = out[numerator].astype("Float64")
    pop = out[pop_col].astype("Float64")
    adj = out["pop_adj"].astype("Float64")
    fut = out["pop_2040"].astype("Float64")
    km2 = out["habitable_km2"].astype("Float64")
    out["demand_ratio"] = (adj / pop.where(pop > 0)).round(3)
    out["pop_adj"] = adj.round(0).astype("Int64")
    out[f"{prefix}_adj"] = (num / adj.where(adj > 0) * scale).round(digits)
    out["demand_growth_2040"] = (fut / adj.where(adj > 0)).round(3)
    out["pop_2040_adj"] = fut.round(0).astype("Int64")
    out[f"{prefix}_2040"] = (num / fut.where(fut > 0) * scale).round(digits)
    out["habitable_km2"] = km2.round(2)
    out[f"{prefix}_per_100km2"] = (num / km2.where(km2 > 0) * 100).round(digits)

    word = areas.UNIT_WORDS[unit]
    for col, what in (("pop_adj", "年齢調整"), ("pop_2040_adj", "2040年の需要"), ("habitable_km2", "可住地面積")):
        if (k := int(out[col].isna().sum())):
            notes.append(f"{what}の値がない{word} {k} 件（{', '.join(out.loc[out[col].isna(), 'area_code'].astype(str).head(5))}）")
    t = out[[numerator, "pop_adj", "pop_2040_adj", "habitable_km2"]].astype(float).sum()
    notes.append(f"需要の重み：{WEIGHT_NOTES[weight]}" + (f"（{min_age}歳以上の階級）" if min_age else ""))
    notes.append(f"全国の需要人口 {t['pop_adj']:,.0f}、2040年 {t['pop_2040_adj']:,.0f}（伸び {t['pop_2040_adj'] / t['pop_adj']:.3f}）、"
                 f"可住地面積 {t['habitable_km2']:,.0f}km²")
    out = out.drop(columns=["pop_2040"])
    cols = [c for c in res.columns] + measure_columns(prefix)
    return out[cols], notes


MEASURE_COLUMNS = ["demand_ratio", "pop_adj", "{p}_adj", "demand_growth_2040", "pop_2040_adj", "{p}_2040",
                   "habitable_km2", "{p}_per_100km2"]


def measure_columns(prefix: str) -> list[str]:
    return [c.format(p=prefix) for c in MEASURE_COLUMNS]


# ---- 地域類型（比べる相手） ---------------------------------------------------------------------

AREA_TYPES = {"metro": "大都市型", "regional": "地方都市型", "sparse": "人口の少ない地域"}
TYPE_UNITS = ("secondary_medical_area", "koso_kuiki")
TYPE_RULE = ("大都市型：人口100万人以上、又は人口密度2,000人/km²以上。地方都市型：人口20万人以上、又は人口10〜20万人かつ人口密度200人/km²以上。"
             "人口の少ない地域：それ以外（新たな地域医療構想等に関する検討会の資料の区分。資料では「過疎地域型」）")


def classify(pop: float, density: float) -> str | None:
    if pd.isna(pop) or pd.isna(density):
        return None
    if pop >= 1_000_000 or density >= 2_000:
        return "metro"
    if pop >= 200_000 or (pop >= 100_000 and density >= 200):
        return "regional"
    return "sparse"


@lru_cache(maxsize=4)
def _area_types_cached(unit: str, sample: bool) -> pd.DataFrame:
    if sample:
        pop = pd.read_csv(paths.FIXTURES / "population_jumin_sample.csv", dtype={"municipality_code": str}, encoding="utf-8-sig")
        land = _read_sample(MUNICIPAL_BASE)
    else:
        pop = pd.read_parquet(paths.PROCESSED / "population_jumin_r8.parquet")
        land = pd.read_parquet(paths.PROCESSED / f"{MUNICIPAL_BASE}.parquet")
    p = areas.population_units(pop)[["municipality_code", "pop_total"]].rename(columns={"municipality_code": "code5"})
    p["area_code"], _ = _unit_key(p["code5"], unit, False)
    pops = p.dropna(subset=["area_code"]).groupby("area_code")["pop_total"].sum().astype(float)
    km2, _ = _land(land, unit, False)
    out = km2.set_index("area_code")[["total_km2"]].join(pops.rename("pop_total"), how="outer").reset_index()
    out["density"] = out["pop_total"] / out["total_km2"]
    out["type"] = [classify(a, b) for a, b in zip(out["pop_total"], out["density"], strict=True)]
    return out


def area_types(unit: str, sample: bool = False) -> pd.DataFrame:
    """二次医療圏・構想区域ごとの地域類型（列 area_code・pop_total・total_km2・density・type）。"""
    if unit not in TYPE_UNITS:
        raise ValueError(f"地域類型は {', '.join(TYPE_UNITS)} だけ")
    return _area_types_cached(unit, sample).copy()
