"""医師・歯科医師・薬剤師統計（令和6年、医師）の二次医療圏・市区町村別の表。

e-Stat の CSV（Shift_JIS）2つを、1行1地域の表にする。
  第22表 医師数，主たる従業地による二次医療圏、市区町村、主たる業務の種別（mr_isi0022.csv）
  第25表 医療施設従事医師数，主たる従業地による二次医療圏、市区町村、主たる診療科別（mr_isi0025.csv）
どちらも1列目が「01北海道」「0101南渡島」「01202函館市」のようなコード付きの地域名で、
都道府県（2桁）→ 二次医療圏の小計（4桁）→ 市区町村（5桁、政令市は区だけで市の合計の行はない）の順に並ぶ。
全国の行はない。記号は「-」（0人）だけ。

変換では、2つの表を地域で横につなぎ、level 列（prefecture・secondary・municipality・ward）を付ける。
足し上げるときは municipality と ward の行だけを使う。
"""

from __future__ import annotations

import re

import pandas as pd

from . import areas, codes, inputs, paths

DATASET = "doctor_survey_r6"
SAMPLE = "doctor_survey_sample.csv"

# 第22表の列（見出しの上から下を「/」でつないだもの）→ 列名
WORK = {
    "総数": "doctors",
    "医療施設の従事者/総数": "med",
    "医療施設の従事者/病院の従事者/総数": "hosp",
    "医療施設の従事者/病院の従事者/開設者又は法人の代表者": "hosp_owner",
    "医療施設の従事者/病院の従事者/勤務者（医育機関附属の病院を除く。）": "hosp_employed",
    "医療施設の従事者/病院の従事者/医育機関附属の病院の勤務者/総数": "hosp_univ",
    "医療施設の従事者/病院の従事者/医育機関附属の病院の勤務者/臨床系の教官又は教員": "hosp_univ_faculty",
    "医療施設の従事者/病院の従事者/医育機関附属の病院の勤務者/臨床系の大学院生": "hosp_univ_grad",
    "医療施設の従事者/病院の従事者/医育機関附属の病院の勤務者/臨床系の教官又は教員及び大学院生以外の従事者": "hosp_univ_other",
    "医療施設の従事者/診療所の従事者/総数": "clinic",
    "医療施設の従事者/診療所の従事者/開設者又は法人の代表者": "clinic_owner",
    "医療施設の従事者/診療所の従事者/勤務者": "clinic_employed",
    "介護老人保健施設の従事者/総数": "roken",
    "介護老人保健施設の従事者/開設者又は法人の代表者": "roken_owner",
    "介護老人保健施設の従事者/勤務者": "roken_employed",
    "介護医療院の従事者/総数": "iryoin",
    "介護医療院の従事者/開設者又は法人の代表者": "iryoin_owner",
    "介護医療院の従事者/勤務者": "iryoin_employed",
    "医療施設・介護老人保健施設・介護医療院以外の従事者/総数": "other_work",
    "医療施設・介護老人保健施設・介護医療院以外の従事者/医育機関の臨床系以外の大学院生": "nonclinical_grad",
    "医療施設・介護老人保健施設・介護医療院以外の従事者/医育機関の臨床系以外の勤務者": "nonclinical_univ",
    "医療施設・介護老人保健施設・介護医療院以外の従事者/医育機関以外の教育機関又は研究機関の勤務者": "research",
    "医療施設・介護老人保健施設・介護医療院以外の従事者/行政機関・産業医・保健衛生業務の従事者/総数": "public_health",
    "医療施設・介護老人保健施設・介護医療院以外の従事者/行政機関・産業医・保健衛生業務の従事者/行政機関": "government",
    "医療施設・介護老人保健施設・介護医療院以外の従事者/行政機関・産業医・保健衛生業務の従事者/産業医": "occupational",
    "医療施設・介護老人保健施設・介護医療院以外の従事者/行政機関・産業医・保健衛生業務の従事者/保健衛生業務": "health_services",
    "その他の者/総数": "misc",
    "その他の者/その他の業務の従事者": "misc_work",
    "その他の者/無職の者": "unemployed",
    "不詳": "work_unknown",
}

# 第25表の主たる診療科 → 列名（dept_ を付ける）
DEPTS = {
    "総数": "total", "内科": "internal", "呼吸器内科": "respiratory", "循環器内科": "cardiology",
    "消化器内科(胃腸内科)": "gastroenterology", "腎臓内科": "nephrology", "脳神経内科": "neurology",
    "糖尿病内科(代謝内科)": "diabetes", "血液内科": "hematology", "皮膚科": "dermatology", "アレルギー科": "allergy",
    "リウマチ科": "rheumatology", "感染症内科": "infectious", "小児科": "pediatrics", "精神科": "psychiatry",
    "心療内科": "psychosomatic", "外科": "surgery", "呼吸器外科": "thoracic_surgery",
    "心臓血管外科": "cardiovascular_surgery", "乳腺外科": "breast_surgery", "気管食道外科": "tracheoesophageal_surgery",
    "消化器外科(胃腸外科)": "gi_surgery", "泌尿器科": "urology", "肛門外科": "anal_surgery",
    "脳神経外科": "neurosurgery", "整形外科": "orthopedics", "形成外科": "plastic_surgery", "美容外科": "cosmetic_surgery",
    "眼科": "ophthalmology", "耳鼻いんこう科": "otolaryngology", "小児外科": "pediatric_surgery", "産婦人科": "obgyn",
    "産科": "obstetrics", "婦人科": "gynecology", "リハビリテーション科": "rehabilitation", "放射線科": "radiology",
    "麻酔科": "anesthesiology", "病理診断科": "pathology", "臨床検査科": "laboratory", "救急科": "emergency", "集中治療科": "intensive_care",
    "臨床研修医": "resident", "全科": "all_departments", "その他": "other", "不詳": "unknown",
}

# 地図で見る診療科のまとめ（指標カードの分子）
GROUPS = {
    "internal_medicine": ["internal", "respiratory", "cardiology", "gastroenterology", "nephrology", "neurology",
                          "diabetes", "hematology", "infectious", "allergy", "rheumatology"],
    "surgical": ["surgery", "thoracic_surgery", "cardiovascular_surgery", "breast_surgery", "tracheoesophageal_surgery",
                 "gi_surgery", "anal_surgery", "pediatric_surgery"],
    "pediatrics": ["pediatrics"],
    "obgyn": ["obgyn", "obstetrics", "gynecology"],
    "emergency": ["emergency"],
    "anesthesiology": ["anesthesiology"],
}

UNITS = ("municipality", "ward")


def _num(v: str) -> float:
    t = str(v).strip()
    if t in ("-", ""):
        return 0.0
    return float(t.replace(",", ""))


def _read(path) -> list[list[str]]:
    with open(path, encoding="cp932") as f:
        return [line.rstrip("\n").split(",") for line in f if line.strip()]


def _level(code: str) -> str:
    if len(code) == 2:
        return "prefecture"
    if len(code) == 4:
        return "secondary"
    return "ward" if codes.is_designated_ward(code) else "municipality"


def _body(rows: list[list[str]], i_first: int, names: list[str]) -> pd.DataFrame:
    """データの行（「01北海道」で始まる行から）を、地域の列と数の列の表にする。"""
    recs, pref, sec = [], None, None
    for r in rows[i_first:]:
        m = re.match(r"^(\d+)(.*)$", r[0].strip())
        if not m:
            continue
        code, name = m[1], m[2].strip()
        lv = _level(code)
        if lv == "prefecture":
            pref, sec = code, None
        elif lv == "secondary":
            sec = code
        rec = {"area_code": code, "area_name": name, "level": lv, "pref_code": pref,
               "secondary_area_code": sec if lv != "prefecture" else None}
        rec.update({n: _num(v) for n, v in zip(names, r[1:1 + len(names)], strict=True)})
        recs.append(rec)
    return pd.DataFrame(recs)


def parse_table22(path) -> pd.DataFrame:
    rows = _read(path)
    i_head = next(i for i, r in enumerate(rows) if len(r) > 2 and r[1].strip() == "総数")
    i_first = next(i for i, r in enumerate(rows) if re.match(r"^\d{2}\D", r[0].strip()))
    heads = rows[i_head:i_first]
    labels = []
    for j in range(1, len(heads[0])):
        parts = [h[j].strip() for h in heads if j < len(h) and h[j].strip()]
        labels.append("/".join(dict.fromkeys(parts)))
    if unknown := [x for x in labels if x not in WORK]:
        raise ValueError(f"第22表の見出しを読めません: {unknown}")
    return _body(rows, i_first, [WORK[x] for x in labels])


def parse_table25(path) -> pd.DataFrame:
    rows = _read(path)
    i_head = next(i for i, r in enumerate(rows) if len(r) > 2 and r[1].strip() == "総数")
    i_first = next(i for i, r in enumerate(rows) if re.match(r"^\d{2}\D", r[0].strip()))
    labels = [h.strip() for h in rows[i_head][1:] if h.strip()]
    if unknown := [x for x in labels if x not in DEPTS]:
        raise ValueError(f"第25表の見出しを読めません: {unknown}")
    return _body(rows, i_first, [f"dept_{DEPTS[x]}" for x in labels])


def check_sums(df: pd.DataFrame, cols: list[str]) -> dict:
    """都道府県・二次医療圏の小計の行と、市区町村（区）の行の合計を照らす。"""
    u = df[df["level"].isin(UNITS)]
    out = {}
    for key, lv in [("pref_code", "prefecture"), ("secondary_area_code", "secondary")]:
        s = u.groupby(key)[cols].sum()
        t = df[df["level"] == lv].set_index("area_code")[cols]
        d = (s.reindex(t.index) - t).abs()
        out[lv] = int((d > 0.5).any(axis=1).sum())
    return out


def parse_dataset(ds: dict):
    from .fetch import raw_path

    files = {f["key"]: f for f in ds["files"]}
    t22 = parse_table22(raw_path(ds["id"], files["t22"]))
    t25 = parse_table25(raw_path(ds["id"], files["t25"]))
    key = ["area_code", "area_name", "level", "pref_code", "secondary_area_code"]
    if t22[key].astype(str).values.tolist() != t25[key].astype(str).values.tolist():
        raise ValueError("第22表と第25表の地域の並びが違います")
    df = pd.concat([t22, t25.drop(columns=key)], axis=1)
    nums = [c for c in df.columns if c not in key]
    pref = df[df["level"] == "prefecture"]
    report = {
        "rows": len(df), "levels": df["level"].value_counts().to_dict(),
        "national": {c: int(pref[c].sum()) for c in ["doctors", "med", "hosp", "clinic", "dept_total", "dept_resident"]},
        "med_equals_dept_total": bool((df["med"] == df["dept_total"]).all()),
        "subtotal_mismatch": check_sums(df, nums),
    }
    print(f"  {len(df):,}行（{report['levels']}）。全国：医師 {report['national']['doctors']:,}人、医療施設の従事者 {report['national']['med']:,}人")
    if any(report["subtotal_mismatch"].values()) or not report["med_equals_dept_total"]:
        print(f"  注意: 小計との不一致 {report['subtotal_mismatch']}、第22表の医療施設の従事者と第25表の総数の一致 {report['med_equals_dept_total']}")
    for c in nums:
        df[c] = df[c].astype("Int64")
    return df, report


# ---- 指標で使う処理 ---------------------------------------------------------------

def load(sample: bool = False) -> pd.DataFrame:
    if sample:
        df = pd.read_csv(paths.FIXTURES / SAMPLE, dtype=str, encoding="utf-8-sig")
        for c in df.columns:
            if c not in ("area_code", "area_name", "level", "pref_code", "secondary_area_code"):
                df[c] = pd.to_numeric(df[c]).astype("Int64")
        return df
    return pd.read_parquet(paths.PROCESSED / f"{DATASET}.parquet")


def counts(df: pd.DataFrame, cols: dict[str, list[str]]) -> pd.DataFrame:
    """市区町村（政令市は区）ごとの医師数（列 code5 と、cols の各列 = 足し合わせる元の列）。"""
    u = df[df["level"].isin(UNITS)]
    out = pd.DataFrame({"code5": u["area_code"].to_numpy()})
    for name, src in cols.items():
        out[name] = u[src].sum(axis=1).astype("Int64").to_numpy()
    return out


def women_15_49(dataset_id: str, sample: bool = False) -> pd.DataFrame:
    """15〜49歳の女性人口（列 pop_women_15_49）。合成サンプルでは男女・5歳階級別のサンプルを使う。"""
    ages = ["age_15_19", "age_20_24", "age_25_29", "age_30_34", "age_35_39", "age_40_44", "age_45_49"]
    if sample:
        p = pd.read_csv(paths.FIXTURES / "population_jumin_age_sample.csv", dtype=str, encoding="utf-8-sig")
        p = p[p["sex"] == "female"].copy()
        names = inputs.population(dataset_id, sample=True)[["municipality_code", "municipality_name"]].drop_duplicates()
        p = p.merge(names, on="municipality_code", how="left")
        p["municipality_name"] = p["municipality_name"].fillna(p["municipality_code"])
        for c in ages:
            p[c] = pd.to_numeric(p[c])
    else:
        p = inputs.population(dataset_id, sex="female")
    p = p.copy()
    p["pop_women_15_49"] = p[ages].sum(axis=1).astype("Int64")
    p["sex"] = "total"  # areas の処理は男女計の行を探すので、この表の中では計として扱う
    return p


def build(data: pd.DataFrame, population: pd.DataFrame, cols: dict[str, list[str]], pop_col: str, value: str,
          unit: str, ward_level: bool = False) -> tuple[pd.DataFrame, list[str]]:
    """医師数（cols の先頭が分子）を、単位ごとの人口10万人あたりにする。政令市は区のまま地域にまとめる。"""
    c = counts(data, cols)
    res, notes = areas.rate_by_unit(c, population, list(cols), pop_col, value, 100_000, 1, unit, ward_level=ward_level)
    first = list(cols)[0]
    notes.append(f"医師統計の市区町村（政令市は区）の合計 {int(c[first].sum()):,}人（分子）。2024年12月31日、主たる従業地による")
    return res, notes
