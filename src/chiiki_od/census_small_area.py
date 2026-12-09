"""令和7年国勢調査 小地域集計（町丁・字等別）の CSV の専用パーサーと、指標スクリプトが使う共通処理。

e-Stat で公表されている都道府県ごとの CSV（Shift_JIS）の形（令和7年、47都道府県で確認）
  1列目        : 行番号
  1〜2行目    : 調査名・表題
  見出し      : 表によって2〜3行。最後の見出し行に列名（市区町村コード、町丁字コード、地域階層レベル、…、値の列）。
                 値の列の名前が「-」のときは、1つ上の見出し行の名前（第3表の総年齢・平均年齢）
  区分の列    : 第3表は「男女」、第6-1表は「世帯員の年齢による世帯の種類」が先頭にあり、区分ごとに同じ地域が繰り返される
  地域階層レベル : 1 市区町村（政令市は区。市の合計行はない）
                   2 町丁字（下の階層がない大字・町）
                   3 大字（下に丁目がある。丁目の合計）
                   4 丁目
  秘匿処理    : 「秘匿地域」の行は値が X。その値は「秘匿先情報」の地域に合算されている
                 （合算先の行は「合算地域あり」で、「合算地域」の列に合算された地域のコード）。
                 丁目の秘匿先が親の大字のこともある（そのとき大字の値は丁目の合計より大きい）
  記号        : "-" は該当なし（0）、"X" は秘匿（欠損にする。0にはしない）

変換後は、区分 × 地域の行を1つの表にする（列 category で区分を区別）。市区町村の行（level 1）も町丁字の行も残す。
検算：区分ごとに、レベル2とレベル3の行の合計が、その市区町村の行（レベル1）と一致するか。
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pandas as pd

# 地域の列（見出しの名前 → 変換後の列名）
AREA_COLUMNS = {
    "市区町村コード": "municipality_code",
    "町丁字コード": "small_area_code",
    "地域階層レベル": "level",
    "秘匿処理": "secret",
    "秘匿先情報": "secret_to",
    "合算地域": "merged_from",
    "都道府県名": "pref_name",
    "政令市・郡・振興局名": "city_group_name",
    "市区町村名": "municipality_name",
    "大字・町名": "oaza_name",
    "字・丁目名": "aza_name",
}

# 表ごとの区分の列と値の列（見出しの名前 → 変換後の列名）。名前で照合するので、並びが変わっても読める
TABLES = {
    "age": {
        "title": "第3表",
        "category": ("男女", {"総数": "total", "男": "male", "女": "female"}),
        "values": {
            "総数": "total",
            "0～4歳": "age_0_4", "5～9歳": "age_5_9", "10～14歳": "age_10_14", "15～19歳": "age_15_19",
            "20～24歳": "age_20_24", "25～29歳": "age_25_29", "30～34歳": "age_30_34", "35～39歳": "age_35_39",
            "40～44歳": "age_40_44", "45～49歳": "age_45_49", "50～54歳": "age_50_54", "55～59歳": "age_55_59",
            "60～64歳": "age_60_64", "65～69歳": "age_65_69", "70～74歳": "age_70_74", "75～79歳": "age_75_79",
            "80～84歳": "age_80_84", "85～89歳": "age_85_89", "90～94歳": "age_90_94", "95～99歳": "age_95_99",
            "100歳以上": "age_100plus", "年齢「不詳」": "age_unknown",
            "（再掲）15歳未満": "age_under15", "（再掲）15～64歳": "age_15_64", "（再掲）65歳以上": "age_65plus",
            "（再掲）75歳以上": "age_75plus", "（再掲）85歳以上": "age_85plus", "（再掲）20～69歳": "age_20_69",
            "総年齢": "total_age", "平均年齢": "mean_age",
        },
        "float": {"mean_age", "total_age"},
    },
    "households": {
        "title": "第6-1表",
        "category": ("世帯員の年齢による世帯の種類", {
            "総数": "all",
            "うち6歳未満世帯員のいる一般世帯": "with_under6",
            "うち18歳未満世帯員のいる一般世帯": "with_under18",
            "うち65歳以上世帯員のいる一般世帯": "with_65plus",
            "うち65歳以上世帯員のみの一般世帯": "only_65plus",
        }),
        "values": {
            "総数": "households",
            "親族のみの世帯": "kin_only",
            "核家族世帯": "nuclear",
            "うち夫婦のみの世帯": "couple_only",
            "うち夫婦と子供から成る世帯": "couple_with_children",
            "核家族以外の世帯": "other_kin",
            "非親族を含む世帯": "with_nonkin",
            "単独世帯": "single",
            "世帯の家族類型「不詳」": "family_type_unknown",
            "（再掲）3世代世帯": "three_generation",
            "（再掲）夫65歳以上、妻60歳以上の夫婦のみの世帯": "elderly_couple_only",
            "（再掲）65歳以上の単独世帯": "elderly_single",
        },
        "float": set(),
    },
}

LEVELS = {1: "市区町村", 2: "町丁字（下の階層なし）", 3: "大字（丁目の合計）", 4: "丁目"}


def _number(s: str):
    s = s.strip()
    if s in ("-", ""):
        return 0
    if s == "X":
        return None
    return float(s.replace(",", ""))


def parse_table(path: Path, table: str, encoding: str = "cp932") -> tuple[pd.DataFrame, dict]:
    """1つの CSV（1都道府県・1表）を、区分 × 地域の行の表にする。"""
    spec = TABLES[table]
    rows = list(csv.reader(io.StringIO(Path(path).read_bytes().decode(encoding))))
    title = next((c for c in rows[1][1:] if c), "") if len(rows) > 1 else ""
    if spec["title"] not in title:
        raise ValueError(f"{Path(path).name}: 表題が {spec['title']} ではありません（{title}）")
    cat_label, cat_map = spec["category"]
    head_i = next((i for i, r in enumerate(rows[:8]) if len(r) > 2 and "市区町村コード" in r), None)
    if head_i is None:
        raise ValueError(f"{Path(path).name}: 見出しの行（市区町村コード）が見つかりません")
    head = rows[head_i]
    above = rows[head_i - 1]
    labels = [h if h not in ("-", "") else (above[i] if i < len(above) else "") for i, h in enumerate(head)]

    idx = {}
    for label, name in {cat_label: "category", **AREA_COLUMNS, **spec["values"]}.items():
        if label not in labels:
            raise ValueError(f"{Path(path).name}: 列「{label}」がありません（公表元で表の形が変わった可能性があります）")
        idx[name] = labels.index(label)

    data, unknown = [], set()
    for r in rows[head_i + 1:]:
        if len(r) < len(head) or not r[idx["municipality_code"]].strip():
            continue
        cat = r[idx["category"]].strip()
        if cat not in cat_map:
            unknown.add(cat)
            continue
        rec = {"category": cat_map[cat]}
        for name in AREA_COLUMNS.values():
            rec[name] = r[idx[name]].strip()
        rec["level"] = int(rec["level"])
        for name in spec["values"].values():
            rec[name] = _number(r[idx[name]])
        data.append(rec)
    if unknown:
        raise ValueError(f"{Path(path).name}: 知らない区分があります: {sorted(unknown)}")
    df = pd.DataFrame(data)
    df["small_area_code"] = df["small_area_code"].replace("-", "")
    df["merged_from"] = df["merged_from"].replace("-", "")
    df["key_code"] = df["municipality_code"] + df["small_area_code"]
    for name in spec["values"].values():
        s = pd.to_numeric(df[name])
        df[name] = s.astype("Float64") if name in spec["float"] else s.round().astype("Int64")
    for c in ("secret", "secret_to", "merged_from", "oaza_name", "aza_name", "city_group_name"):
        df[c] = df[c].replace("", pd.NA).replace("-", pd.NA).astype("string")

    # 検算：区分ごとに、レベル2・3の行の合計が市区町村の行と一致するか（丁目の値は大字に含まれる）
    first = next(iter(spec["values"].values()))
    mism = []
    for (cat, code), g in df.groupby(["category", "municipality_code"]):
        top = g.loc[g.level == 1, first]
        if len(top) != 1:
            mism.append(f"{cat} {code}: 市区町村の行が {len(top)} 行")
            continue
        s = g.loc[g.level.isin([2, 3]), first].sum()
        if int(s) != int(top.iat[0]):
            mism.append(f"{cat} {code}: {int(s)}≠{int(top.iat[0])}")
    report = {
        "title": title,
        "rows": len(df),
        "levels": {LEVELS[k]: int(v) for k, v in df.loc[df.category == df.category.iat[0], "level"].value_counts().sort_index().items()},
        "secret_rows": int((df.secret == "秘匿地域").sum()),
        "subtotal_mismatches": mism,
    }
    return df, report


def parse_dataset(ds: dict):
    """47都道府県のファイルを1つの表にする（datasets/<id>.yaml の parser_options.table に表の種類）。"""
    from .fetch import raw_path

    table = ds["parser_options"]["table"]
    frames, report = [], {}
    for fs in ds["files"]:
        df, rep = parse_table(raw_path(ds["id"], fs), table, fs.get("encoding", "cp932"))
        pref = df["municipality_code"].str[:2].unique()
        if list(pref) != [fs["key"][1:]]:
            raise ValueError(f"{fs['key']}: ファイルの都道府県コードが {list(pref)} です")
        if rep["subtotal_mismatches"]:
            print(f"  注意: {fs['key']} の町丁字の合計が市区町村の値と一致しません: {rep['subtotal_mismatches'][:5]}")
        report[fs["key"]] = rep
        frames.append(df)
    out = pd.concat(frames, ignore_index=True)
    out.insert(0, "pref_code", out["municipality_code"].str[:2])
    first = next(iter(TABLES[table]["values"].values()))
    muni = out[(out.level == 1) & (out.category == out.category.iat[0])]
    print(f"  市区町村（政令市は区）{len(muni):,}、町丁字など {int((out.level > 1).sum() / out.category.nunique()):,}、"
          f"全国の{first} {int(muni[first].sum()):,}")
    return out, report


# ---- 指標スクリプトが使う共通処理 ------------------------------------------------

AGE = "census_r7_small_area_age"
HOUSEHOLDS = "census_r7_small_area_households"


def load(dataset_id: str, sample: bool = False) -> pd.DataFrame:
    """変換後の表（区分 × 地域）。sample=True なら tests/fixtures の合成サンプルの CSV を同じパーサーで読む。"""
    from . import paths

    if sample:
        table = {AGE: "age", HOUSEHOLDS: "households"}[dataset_id]
        name = {"age": "census_small_area_h03_sample.csv", "households": "census_small_area_h06_01_sample.csv"}[table]
        df, _ = parse_table(paths.FIXTURES / name, table)
        df.insert(0, "pref_code", df["municipality_code"].str[:2])
        return df
    return pd.read_parquet(paths.PROCESSED / f"{dataset_id}.parquet")


def municipal(df: pd.DataFrame, category: str, cols: list[str]) -> pd.DataFrame:
    """市区町村（政令市は区）の行。列 municipality_code・municipality_name と cols。"""
    m = df[(df.level == 1) & (df.category == category)]
    return m[["municipality_code", "municipality_name", *cols]].reset_index(drop=True)


def small_areas(df: pd.DataFrame, category: str, cols: list[str]) -> pd.DataFrame:
    """町丁字の行（レベル2〜4）。秘匿の地域は値が欠損で、値は秘匿先の地域に入っている。"""
    m = df[(df.level > 1) & (df.category == category)]
    keep = ["key_code", "municipality_code", "small_area_code", "level", "municipality_name", "oaza_name", "aza_name",
            "secret", "secret_to", "merged_from", *cols]
    return m[keep].reset_index(drop=True)


def household_share(
    households: pd.DataFrame,
    age: pd.DataFrame,
    category: str,
    column: str,
    num: str,
    value: str,
    unit: str = "municipality",
    ward_level: bool = False,
) -> tuple[pd.DataFrame, list[str]]:
    """一般世帯に占める割合（％）を、市区町村・二次医療圏・構想区域・都道府県ごとに。

    分子は第6-1表の区分 category の列 column（例：区分 all の elderly_couple_only、区分 only_65plus の households）、
    分母は区分 all の一般世帯数（households）。どちらも市区町村（政令市は区）の行の原数値。
    値の確からしさの目安に、年齢「不詳」の人の割合（第3表）と、家族類型「不詳」の一般世帯の割合の列を足す。
    列：area_code・area_name・num・households・value・age_unknown_pct・family_type_unknown_pct
    """
    from . import areas

    n = municipal(households, category, [column]).rename(columns={"municipality_code": "code5", column: num})
    d = municipal(households, "all", ["households", "family_type_unknown"])
    if set(n["code5"]) != set(d["municipality_code"]):
        raise ValueError(f"第6-1表の区分 {category} と総数で、市区町村の行が一致しません")
    res, notes = areas.rate_by_unit(n, d, [num], "households", value, 100, 1, unit, ward_level=ward_level)
    ft, _ = areas.rate_by_unit(d.rename(columns={"municipality_code": "code5"}), d, ["family_type_unknown"], "households",
                               "family_type_unknown_pct", 100, 1, unit, ward_level=ward_level)
    unk = municipal(age, "total", ["age_unknown", "total"])
    q, _ = areas.rate_by_unit(unk.rename(columns={"municipality_code": "code5"}), unk, ["age_unknown"], "total",
                              "age_unknown_pct", 100, 1, unit, ward_level=ward_level)
    res = res.merge(q[["area_code", "age_unknown_pct"]], on="area_code", how="left", validate="one_to_one")
    res = res.merge(ft[["area_code", "family_type_unknown_pct"]], on="area_code", how="left", validate="one_to_one")
    notes.append("分子・分母とも令和7年国勢調査（2025年10月1日）の原数値。分母は一般世帯（施設等の世帯を含まない）")
    return res, notes
