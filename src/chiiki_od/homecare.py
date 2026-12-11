"""在宅医療にかかる地域別データ集（厚生労働省）。

e-Stat や診療報酬の届出情報などの在宅医療に関する統計を、1,741の市区町村（政令市は市）ごとに集めた Excel ファイル。
シートは年ごと（「R6年」「R５年」…）で、1列が1項目（項目番号は「（出典情報）」のシートの整理番号）。
訪問診療・往診・看取り・歯科訪問診療の件数は、医療施設調査（静態調査）の特別集計で、3年に1回だけ入る（令和5年のシートは2023年9月の1か月）。

変換では「R6年」「R５年」「R2年」「H29年」「H26年」のシートを、1行1市区町村×年（year 列）の表にし、項目番号を列名（i13 など）にする。
項目の名前・時点・単位・全国計はコードブック（codebooks/homecare_area_data_r6.csv）に残す。
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata

import numpy as np
import pandas as pd

from . import areas, paths

DATASET = "homecare_area_data_r6"
# シート名（全角・半角と空白をそろえたもの）→ year。訪問診療などの件数があるのは医療施設調査（静態）の年だけ
# （平成26・29年、令和2・5年の9月）。「(旧)」のシートは使わない（件数の項目は新しいシートと同じ値）
SHEETS = {"R6年": "r6", "R5年": "r5", "R2年": "r2", "H29年": "h29", "H26年": "h26"}
YEAR_LABEL = {"r6": "令和6年", "r5": "令和5年", "r2": "令和2年", "h29": "平成29年", "h26": "平成26年"}
SAMPLE = "homecare_area_data_sample.csv"
ID_COLS = ["year", "pref_code", "secondary_area_code", "municipality_code", "pref_name", "municipality_name", "kubun"]


def _norm(s) -> str:
    return re.sub(r"\s", "", unicodedata.normalize("NFKC", str(s)))


def _num(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return np.nan


def _as_of(v, year: str = "") -> str:
    """データ時点（Excel の日付の通し番号なら日付に、「R5.9月間」などの文字はそのまま）。

    平成のシートは元号を書かずに「29.10.1」「29.9月間」とあるので、日付にするか「H」を付ける。
    """
    x = _num(v)
    if not np.isnan(x) and 20000 < x < 80000:
        return (dt.date(1899, 12, 30) + dt.timedelta(days=int(x))).isoformat()
    t = str(v).strip()
    if year.startswith("h") and re.match(r"\d", t):
        if m := re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", t):
            return dt.date(1988 + int(m[1]), int(m[2]), int(m[3])).isoformat()
        t = f"H{t}"
    # 「R29月間」「H299月間」（元のファイルで点が抜けている）→「R2.9月間」「H29.9月間」
    era = year[:1].upper() + year[1:]
    if year and t.endswith("月間") and t.startswith(era) and not t.startswith(f"{era}."):
        t = f"{era}.{t[len(era):]}"
    return t


def item_names(rows: list[list]) -> dict[int, str]:
    """「（出典情報）」のシートの整理番号 → 項目名。「うち…」は直前の項目名を前に付ける。"""
    out, parent = {}, ""
    for r in rows:
        if len(r) < 3:
            continue
        n = _num(r[1])
        if np.isnan(n):
            continue
        name = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(r[2]))).strip()
        if name.startswith("うち"):
            name = f"{re.sub(r' (施設数|実施件数)$', '', parent)} {name}"
        else:
            parent = name
        out[int(n)] = name
    return out


def parse_sheet(rows: list[list], year: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """1つの年のシート → 市区町村の表と、項目ごとの時点・単位・全国計。"""
    first = [_norm(r[5]) if len(r) > 5 else "" for r in rows]
    i_item = first.index("(項目番号)")
    # 「都道府県コード」の見出しの行（令和2年のシートは「都道府県コ０ド」と誤記されている）
    i_unit = next(i for i, r in enumerate(rows) if len(r) > 1 and _norm(r[1]).startswith("都道府県コ"))
    i_nat = next(i for i, r in enumerate(rows) if len(r) > 4 and _norm(r[4]) == "(全国計)")
    cols = {j: int(_num(v)) for j, v in enumerate(rows[i_item]) if j >= 7 and not np.isnan(_num(v))}
    recs = []
    for r in rows[i_unit + 1:]:
        code = _num(r[3]) if len(r) > 3 else np.nan
        if np.isnan(code):
            continue
        sec = _num(r[2])
        recs.append({
            "year": year, "pref_code": f"{int(_num(r[1])):02d}",
            "secondary_area_code": f"{int(sec):04d}" if not np.isnan(sec) and sec > 0 else None,
            "municipality_code": f"{int(code):05d}", "pref_name": str(r[4]).strip(), "municipality_name": str(r[5]).strip(),
            "kubun": str(r[6]).strip(), **{f"i{n:02d}": _num(r[j]) for j, n in cols.items()},
        })
    df = pd.DataFrame(recs)
    meta = pd.DataFrame([{"year": year, "item": n, "column": f"i{n:02d}", "as_of": _as_of(rows[i_item + 1][j], year),
                          "unit": str(rows[i_unit][j]).strip(), "national_total": _num(rows[i_nat][j])}
                         for j, n in cols.items()])
    meta["sum_of_rows"] = [df[c].sum() for c in meta["column"]]
    meta["sum_matches_total"] = (meta["sum_of_rows"] - meta["national_total"]).abs() < 0.5
    pct = meta["unit"].str.contains("％|%")  # 割合（自宅死の割合など）は足し上げられない
    meta.loc[pct, "sum_of_rows"] = np.nan
    meta["sum_matches_total"] = meta["sum_matches_total"].where(~pct, pd.NA).astype("boolean")
    return df, meta


def parse_dataset(ds: dict):
    import python_calamine as pc

    from .fetch import raw_path

    wb = pc.CalamineWorkbook.from_path(str(raw_path(ds["id"], ds["files"][0])))
    by_name = {_norm(s): s for s in wb.sheet_names}
    names = item_names(wb.get_sheet_by_name(by_name["(出典情報)"]).to_python(skip_empty_area=False))
    frames, metas = [], []
    for sheet, year in SHEETS.items():
        df, meta = parse_sheet(wb.get_sheet_by_name(by_name[sheet]).to_python(skip_empty_area=False), year)
        frames.append(df)
        metas.append(meta)
    df = pd.concat(frames, ignore_index=True)
    item_cols = sorted([c for c in df.columns if c.startswith("i")], key=lambda c: int(c[1:]))
    df = df[ID_COLS + item_cols]
    cb = pd.concat(metas, ignore_index=True)
    cb.insert(2, "label", cb["item"].map(names))
    bad = cb[cb["sum_matches_total"].eq(False)]
    report = {"rows": {y: int((df["year"] == y).sum()) for y in SHEETS.values()},
              "items": {y: int((cb["year"] == y).sum()) for y in SHEETS.values()},
              "sum_mismatch": bad[["year", "column", "national_total", "sum_of_rows"]].to_dict("records"),
              "symbols_as_missing": int(df[item_cols].isna().sum().sum())}
    for y, n in report["rows"].items():
        print(f"  {y}：{n:,}市区町村、項目 {report['items'][y]}")
    if len(bad):
        print(f"  注意: 市区町村の合計が全国計と合わない項目 {len(bad)}：{', '.join(bad['year'] + '.' + bad['column'])}")
    return df, report, {"__codebook__": cb}


# ---- 指標で使う処理 ---------------------------------------------------------------

def load(sample: bool = False) -> pd.DataFrame:
    if sample:
        df = pd.read_csv(paths.FIXTURES / SAMPLE, dtype=str, encoding="utf-8-sig")
        for c in df.columns:
            if re.fullmatch(r"i\d\d", c):
                df[c] = pd.to_numeric(df[c])
        return df
    return pd.read_parquet(paths.PROCESSED / f"{DATASET}.parquet")


def counts(df: pd.DataFrame, year: str, spec: dict[str, list[str]]) -> pd.DataFrame:
    """年 year の市区町村ごとの件数（列 code5 と spec の列。spec は 列名 → 足し合わせる項目の列）。"""
    d = df[df["year"] == year]
    out = pd.DataFrame({"code5": d["municipality_code"].map(areas.safe_code5)})
    for name, items in spec.items():
        out[name] = d[items].sum(axis=1, min_count=len(items)).to_numpy()
    return out.reset_index(drop=True)


def region_table(c: pd.DataFrame, population: pd.DataFrame, cols: list[str], rate_col: str, unit: str,
                 pop_col: str = "pop_75plus", scale: int = 100_000, digits: int = 1,
                 ward_level: bool = False) -> tuple[pd.DataFrame, list[str]]:
    """市区町村（政令市は市）の件数を、政令市は区に配ってから、単位ごとの人口あたりの値にする。cols の先頭が分子。"""
    c = c.copy()
    c["code5"], notes0 = areas.to_current(c["code5"])
    split, notes = areas.split_cities_to_wards(c, population, cols, pop_col)
    notes = [*notes0, *notes]
    if (n := int(split[cols].isna().any(axis=1).sum())):
        notes.append(f"値のない市区町村 {n} は0として足した")
    split[cols] = split[cols].fillna(0)
    res, n2 = areas.rate_by_unit(split, population, cols, pop_col, rate_col, scale, digits, unit, ward_level=ward_level)
    return res, [*notes, *n2]


def designated_city_note(pop_label: str = "75歳以上人口") -> str:
    """政令市を区に配ったことの注記。"""
    return (f"データ集は政令市を市の合計だけで載せているので、区の{pop_label}の割合で区に配ってから構想区域・二次医療圏にまとめた"
            "（区が2つの構想区域に分かれる川崎市は、川崎北部・川崎南部とも川崎市全体と同じ人口あたりの値になる）")


def build(data: pd.DataFrame, population: pd.DataFrame, year: str, spec: dict[str, list[str]], value: str, unit: str,
          ward_level: bool = False, pop_col: str = "pop_75plus", pop_label: str = "75歳以上人口") -> tuple[pd.DataFrame, list[str]]:
    """指標の表（地域ごとの件数・人口・人口10万人あたり）。spec の先頭が分子。"""
    c = counts(data, year, spec)
    res, notes = region_table(c, population, list(spec), value, unit, pop_col=pop_col, ward_level=ward_level)
    if unit != "municipality" or ward_level:
        notes.append(designated_city_note(pop_label))
    tot = c[list(spec)[0]].sum()
    notes.append(f"データ集の市区町村の合計 {int(tot):,}（分子）")
    return res, notes


def share(df: pd.DataFrame, num: str, den: str, digits: int = 1) -> pd.Series:
    """件数どうしの割合（％。分母が0なら欠損）。"""
    d = df[den].astype("Float64")
    return (df[num].astype("Float64") / d.where(d > 0) * 100).round(digits)


# ---- 推移（医療施設調査の年の4時点） ------------------------------------------------

# 件数のある年のシート → 時点の名前と、分母に使う住民基本台帳人口（件数の月の翌年1月1日）
TREND_YEARS = {"h26": "2014年9月", "h29": "2017年9月", "r2": "2020年9月", "r5": "2023年9月"}
TREND_POPULATION = {"h26": "population_jumin_h27", "h29": "population_jumin_h30",
                    "r2": "population_jumin_r3", "r5": "population_jumin_r6"}


def trend_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    """推移の指標の入力（データ集と、時点ごとの人口）。合成サンプルでは、前の時点ほど75歳以上人口を3%ずつ少なくする。"""
    from . import inputs

    out = {"data": load(sample=sample)}
    n = len(TREND_YEARS)
    for k, y in enumerate(TREND_YEARS):
        if sample:
            p = inputs.population(TREND_POPULATION[y], sample=True).copy()
            p["pop_75plus"] = (p["pop_75plus"].astype("Float64") * (1 - 0.03 * (n - 1 - k))).round().astype("Int64")
        else:
            p = inputs.population(TREND_POPULATION[y])
        out[f"pop_{y}"] = p
    return out


def build_trend(data: pd.DataFrame, spec: dict[str, list[str]], value: str, unit: str, ward_level: bool = False,
                **pops: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """時点ごとに build を呼び、縦に並べる（列 survey_month が時点）。政令市は時点ごとの区の人口で区に配る。"""
    num = list(spec)[0]
    frames, notes = [], []
    city_note = designated_city_note()
    for y, label in TREND_YEARS.items():
        res, n = build(data, pops[f"pop_{y}"], y, spec, value, unit, ward_level)
        res.insert(2, "survey_month", label)
        frames.append(res)
        notes += [f"{label}：{x}" for x in n if x != city_note]
        tot = res[[num, "pop_75plus"]].sum()
        notes.append(f"{label}：全体 {tot[num] / tot['pop_75plus'] * 100_000:.1f}"
                     f"（{int(tot[num]):,}件／75歳以上 {int(tot['pop_75plus']):,}人）")
    if unit != "municipality" or ward_level:
        notes.append(city_note.replace("区の75歳以上人口", "時点ごとの区の75歳以上人口"))
    t = pd.concat(frames, ignore_index=True)
    # 地域名は最新の時点の名前にそろえる（古い人口の表は「松前郡松前町」のように郡名が付き、市制施行前の町の名前もある）
    latest = t[t["survey_month"] == list(TREND_YEARS.values())[-1]].set_index("area_code")["area_name"]
    t["area_name"] = t["area_code"].map(latest).fillna(t["area_name"])
    return t.sort_values(["area_code", "survey_month"]).reset_index(drop=True), notes
