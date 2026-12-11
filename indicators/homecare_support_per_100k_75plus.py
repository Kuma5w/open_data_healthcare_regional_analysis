"""在宅療養支援診療所・病院の数（75歳以上人口10万人あたり）と、在宅療養後方支援病院の数

指標カード: indicators/homecare_support_per_100k_75plus.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
地方厚生局の届出受理医療機関名簿（医科）の受理記号で数え、所在地の市区町村は住所から読む（chiiki_od.kouseikyoku）。
市区町村の値を二次医療圏・構想区域・都道府県にまとめる方法と人口の扱いは chiiki_od.areas による。
"""

from __future__ import annotations

import unicodedata

import pandas as pd

from chiiki_od import areas, inputs, kouseikyoku, paths

DATASET = "kouseikyoku_todokede_ika_r8"
POPULATION = "population_jumin_r8"  # 名簿の時点（令和8年10・11月）に近い令和8年1月1日
SAMPLE = "kouseikyoku_todokede_sample.csv"
SCALE = 100_000
COLUMNS = ["pref_code", "facility_number", "facility_name", "address", "filing_symbol", "medical_code", "as_of"]

# 受理記号（NFKC でそろえたもの）→（種類, 機能強化型か）。在支診２ア・２イは連携型の機能強化型
SYMBOLS = {
    "支援診1": ("clinic", True), "支援診2ア": ("clinic", True), "支援診2イ": ("clinic", True), "支援診3": ("clinic", False),
    "支援病1": ("hospital", True), "支援病2": ("hospital", True), "支援病3": ("hospital", False),
    "在後病": ("backup", False),
}
COUNTS = ["support_facilities", "support_clinics", "support_clinics_enhanced", "support_hospitals",
          "support_hospitals_enhanced", "backup_hospitals"]  # 先頭が分子
VALUE = "support_per_100k_75plus"


def load_filings(sample: bool = False) -> pd.DataFrame:
    if sample:
        return pd.read_csv(paths.FIXTURES / SAMPLE, dtype=str, encoding="utf-8")
    df = pd.read_parquet(paths.PROCESSED / f"{DATASET}.parquet", columns=COLUMNS)
    return df.astype("string").astype(object)


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"filings": load_filings(sample=sample), "population": inputs.population(POPULATION, sample=sample)}


def facilities(filings: pd.DataFrame, population: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """1行1医療機関（在支診・在支病・在後病のどれかを届け出たもの）。列 code5 は住所から読んだ市区町村（政令市は区）。"""
    sym = filings["filing_symbol"].map(lambda s: unicodedata.normalize("NFKC", str(s)).replace(" ", ""))
    f = filings.assign(kind=sym.map(lambda s: SYMBOLS.get(s, (None, False))[0]),
                       enhanced=sym.map(lambda s: SYMBOLS.get(s, (None, False))[1]))
    f = f[f["kind"].notna()].copy()
    f["key"] = f["pref_code"].astype(str).str.zfill(2) + "-" + f["facility_number"].astype(str)
    g = f.groupby("key").agg(pref_code=("pref_code", "first"), facility_name=("facility_name", "first"),
                             address=("address", "first"))
    for kind in ("clinic", "hospital", "backup"):
        g[kind] = f[f["kind"] == kind].groupby("key").size().reindex(g.index).fillna(0).gt(0)
        g[f"{kind}_enhanced"] = f[(f["kind"] == kind) & f["enhanced"]].groupby("key").size().reindex(g.index).fillna(0).gt(0)
    names = kouseikyoku.municipality_names(population)
    found = [kouseikyoku.municipality_from_address(p, a, names) for p, a in zip(g["pref_code"], g["address"], strict=True)]
    g["code5"] = [c for c, _ in found]
    g["how"] = [h for _, h in found]
    notes = [f"在宅療養支援診療所 {int(g['clinic'].sum()):,}（機能強化型 {int(g['clinic_enhanced'].sum()):,}）、"
             f"在宅療養支援病院 {int(g['hospital'].sum()):,}（機能強化型 {int(g['hospital_enhanced'].sum()):,}）、"
             f"在宅療養後方支援病院 {int(g['backup'].sum()):,}"]
    if (n := int((g["how"] == "inside").sum())):
        notes.append(f"住所の先頭ではなく途中に市区町村名があった医療機関 {n}（「三宅島三宅村」など）")
    if (n := int(g["code5"].isna().sum())):
        notes.append(f"住所から市区町村が読めない医療機関 {n} は地域の値に入れていない（{', '.join(g.loc[g['code5'].isna(), 'address'].head(3))}）")
    return g.reset_index(), notes


def compute(
    filings: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False
) -> tuple[pd.DataFrame, list[str]]:
    g, notes = facilities(filings, population)
    c = pd.DataFrame({
        "code5": g["code5"],
        "support_facilities": (g["clinic"] | g["hospital"]).astype(int),
        "support_clinics": g["clinic"].astype(int),
        "support_clinics_enhanced": g["clinic_enhanced"].astype(int),
        "support_hospitals": g["hospital"].astype(int),
        "support_hospitals_enhanced": g["hospital_enhanced"].astype(int),
        "backup_hospitals": g["backup"].astype(int),
    }).dropna(subset=["code5"])
    res, more = areas.rate_by_unit(c, population, COUNTS, "pop_75plus", VALUE, SCALE, 1, unit, ward_level=ward_level)
    res["support_clinics_per_100k_75plus"] = (res["support_clinics"] / res["pop_75plus"].astype("Float64").where(res["pop_75plus"] > 0) * SCALE).round(1)
    res["backup_hospitals_per_100k_75plus"] = (res["backup_hospitals"] / res["pop_75plus"].astype("Float64").where(res["pop_75plus"] > 0) * SCALE).round(1)
    return res, notes + more
