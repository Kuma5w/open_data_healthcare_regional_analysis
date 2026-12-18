"""町丁字の地図：令和7年国勢調査の小地域集計を、令和2年国勢調査の小地域境界（e-Stat）につなぐ。

令和7年の小地域の境界はまだ公表されていないので、令和2年の境界（データセット census_r2_small_area_boundary）を使う。
境界の地物ごとに、つなぎ方を次の順で決める（match）：

1. コード：大字（コードの先頭9桁）の中の町丁字のコードの集まりが、令和7年と令和2年で同じで、名前も食い違わない
   → 町丁字ごとに値を当てる。
2. 大字のコード：1. にならなかった地物で、同じ大字のコードが令和7年にあり、名前が食い違わない → 令和7年の大字の値を当てる。
3. 名前：同じ市区町村（区の再編があった政令市は同じ市）の中で、令和7年の大字の名前が地物の名前の頭にあるもの
   （長いほうを優先）→ その大字の値を当てる（住居表示などで、町と字の分け方が変わったところ）。
4. 令和7年の地区をまとめた：境界につながらなかった令和7年の大字のうち、同じ名前の大字がほかの地物にあるもの
   （住居表示で大字から分かれた町など）は、その地物にまとめて合計を当てる。
同じ令和7年の地区が2つの地物に入るときは、その地物どうしを1つにまとめる（二重に数えない）。
1. で町丁字ごとにつないだ大字は、2.〜3. では使わない（大字の計と町丁字を二重に数えない）。
残った令和7年の大字は「境界なし」の一覧に、残った令和2年の地物は値のない地物にする。

水面（境界の HCODE が 8154。港・湾・湖・川など）：つなぎ方（上の 1.〜4.）と秘匿の扱いには、ほかの地物と同じように使う
（大字の中のコードの集まりを比べるため。値は令和7年の地区のもの）。地図に描く形からは除く。人の住む地区に水面の部分が
あるときは陸の部分だけを描き、水面だけの地物（unit_level「水面」）は描かない（地図に載った人口にも入れない）。
秘匿の水面の地区が陸の地区に合算されるとき（舞鶴湾 → 舞鶴市四所白杉 など）も、陸の地区の形だけになる。

秘匿の地区（値が「X」）：値は合算先の地区に含まれている。合算先がほかの地物にあるときは、秘匿の地区の形を
その地物に足す（合算された値が、両方の範囲を表す）。合算先が地物になっていない（大字の計に合算など）ときは、
値のない地物にする。秘匿の値を計算で戻すことはしない。

出力（chiiki-od small-area-map）：
- サイト用（site/small_area/）：都道府県ごとの TopoJSON（隣どうしの境界線を共有し、弧ごとに約10mに単純化）と値の CSV、
  index.json（指標・色の区切り・つながった割合・出典）。サイトはこれを描くだけで、値を計算しない。
- 手元用（--gpkg）：都道府県ごとの GeoPackage（形は元のまま）と、確認用の画像（--png）。

geopandas・pyogrio（pip install -e ".[geo]"）が要る。
"""

from __future__ import annotations

import json
import re
import tempfile
import unicodedata
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from . import __version__, manifest, paths

BOUNDARY = "census_r2_small_area_boundary"
SITE_DIR = "small_area"
CRS = "EPSG:6668"  # JGD2011 緯度経度
WATER_HCODE = 8154  # 境界データの HCODE：8101＝町丁・字等、8154＝水面調査区（港・湾・湖・川など）
SIMPLIFY_DEG = 0.0001  # サイト用の単純化（約10m）
QUANTIZATION = 100_000

AGE_COLS = {"total": "pop_total", "age_unknown": "age_unknown", "age_65plus": "pop_65plus", "age_75plus": "pop_75plus",
            "age_85plus": "pop_85plus"}
HH_COLS = {"households": "households", "elderly_couple_only": "hh_elderly_couple", "elderly_single": "elderly_single"}
HH_CAT_COLS = {"with_65plus": "hh_with_65plus", "only_65plus": "hh_only_65plus"}
COUNT_COLS = [*AGE_COLS.values(), *HH_COLS.values(), *HH_CAT_COLS.values()]

# 地図の指標：分子・分母・名前・色の区切り（全国で同じ区切り。都道府県どうしで色を比べられる）
METRICS = {
    "aging_rate": {"numerator": "pop_65plus", "denominator": "known_age", "label": "高齢化率",
                   "description": "65歳以上人口 ÷ 年齢「不詳」を除く人口 × 100", "breaks": [20, 25, 30, 35, 40, 45, 50]},
    "share_75plus": {"numerator": "pop_75plus", "denominator": "known_age", "label": "75歳以上の割合",
                     "description": "75歳以上人口 ÷ 年齢「不詳」を除く人口 × 100", "breaks": [10, 15, 20, 25, 30, 35, 40]},
    "alone_pct": {"numerator": "elderly_single", "denominator": "pop_65plus", "label": "65歳以上のうち一人暮らしの割合",
                  "description": "65歳以上の単独世帯数 ÷ 65歳以上人口 × 100", "breaks": [10, 15, 20, 25, 30, 35, 40]},
    "only65_hh_pct": {"numerator": "hh_only_65plus", "denominator": "households", "label": "65歳以上の世帯員だけの世帯の割合",
                      "description": "65歳以上の世帯員だけの一般世帯数 ÷ 一般世帯数 × 100", "breaks": [20, 30, 40, 50, 60, 70, 80]},
    "age_unknown_pct": {"numerator": "age_unknown", "denominator": "pop_total", "label": "年齢「不詳」の割合",
                        "description": "年齢「不詳」の人口 ÷ 人口 × 100（値の確からしさの目安）", "breaks": [1, 2, 5, 10, 20, 30, 50]},
}
COLUMN_LABELS = {
    "code": "地物のコード（令和7年の地区コード。大字は9桁、まとめたものは「+」でつなぐ。R2: で始まるものは令和2年の境界だけ）",
    "unit_level": "地物の単位（町丁字／大字／複数の地区をまとめた／秘匿／令和7年の値なし）",
    "match": "つなぎ方（コード／大字のコード／名前／名前（令和7年の地区をまとめた）／なし）",
    "municipality_code": "市区町村コード（令和7年。政令市は区）",
    "municipality_name": "市区町村名（令和7年）",
    "area_name": "地区名（令和7年）",
    "pop_total": "人口（総数）",
    "age_unknown": "年齢「不詳」の人口",
    "pop_65plus": "65歳以上人口",
    "pop_75plus": "75歳以上人口",
    "pop_85plus": "85歳以上人口",
    "households": "一般世帯数",
    "hh_elderly_couple": "夫65歳以上・妻60歳以上の夫婦のみの一般世帯数",
    "elderly_single": "65歳以上の単独世帯数（一人暮らしの高齢者）",
    "hh_with_65plus": "65歳以上の世帯員のいる一般世帯数",
    "hh_only_65plus": "65歳以上の世帯員だけの一般世帯数",
    **{k: f"{m['label']}（％）：{m['description']}" for k, m in METRICS.items()},
    "merged_secret": "この地物に形を足した秘匿の地区のコード",
    "note": "注記",
    "r2_key_codes": "令和2年の境界のコード（;区切り）",
    "r2_name": "令和2年の境界の名前（先頭の1つ）",
    "r2_pop_2020": "令和2年の人口（境界データの JINKO の合計）",
}
SITE_COLUMNS = ["code", "unit_level", "match", "municipality_code", "municipality_name", "area_name", *COUNT_COLS,
                *METRICS, "note", "r2_pop_2020"]
CAVEATS = [
    "令和7年の小地域の境界はまだ公表されていないため、令和2年の境界に令和7年の値を当てています。5年の間に区域が変わった地区は形がずれます。",
    "住居表示などで新しくできた町が令和2年の境界につながらないとき、その人口は地図に載りません（元の大字の地物には、新しい町を除いた残りの値が載ります）。都道府県ごとの「地図に載った人口の割合」と、つながらなかった地区の数を下に示しています。",
    "人口の少ない地区は、割合が大きく動きます。地図の色だけで判断せず、地区にマウスを当てて人数（分子 ÷ 分母）を確かめてください。",
    "値は原数値です。年齢「不詳」の人は年齢別の人口に入りません（指標「年齢「不詳」の割合」で確かめられます）。",
    "秘匿の地区（人数が少ないため値が「X」の地区）は、値が合算先の地区に含まれています。合算先が地図の地物にあるときは形を合算先に足し、ないとき（大字の計に合算など）は値なしにしています。",
    "水面（港・湾・湖など。境界データの水面調査区）は地図に描いていません。人の住む地区に水面の部分があるときは陸の部分だけを描き、水面だけの地区は地図に載りません（水面に住む人がいれば、その人数は「地図に載った人口」に入りません）。",
    "形は表示用に約10mの精度に単純化しています。元の精度の地図ファイル（GeoPackage）は chiiki-od small-area-map --gpkg で作れます。",
]
CHOME = re.compile(r"[〇一二三四五六七八九十百]+丁目$")
KANJI_DIGIT = dict(zip("〇一二三四五六七八九", "0123456789", strict=True))
KANJI_NUM = re.compile(r"[〇一二三四五六七八九十百]+")
PLACEHOLDER = re.compile(r"^町丁字コード\d+の計$")
WARD_CITY = re.compile(r"^(.+?市).+区$")


def _geo():
    try:
        import geopandas as gpd
        import shapely
    except ImportError as e:  # pragma: no cover
        raise SystemExit('町丁字の地図には geopandas と pyogrio が要ります：pip install -e ".[geo]"') from e
    return gpd, shapely


# ---- 境界データの取り込み（chiiki-od convert census_r2_small_area_boundary） -----------------------------------

BOUNDARY_COLUMNS = {"KEY_CODE": "key_code", "PREF": "pref_code", "CITY": "city", "S_AREA": "s_area", "PREF_NAME": "pref_name",
                    "CITY_NAME": "city_name", "S_NAME": "s_name", "HCODE": "hcode", "AREA": "area_m2", "JINKO": "pop_2020",
                    "SETAI": "households_2020"}


def parse_boundary_dataset(ds: dict) -> tuple[pd.DataFrame, dict]:
    """都道府県ごとの ZIP（Shapefile）を1つの表にする。形は WKB（JGD2011 緯度経度）で列 geometry に入れる。"""
    from .fetch import raw_path

    gpd, shapely = _geo()
    frames, report = [], {}
    for fs in ds["files"]:
        src = raw_path(ds["id"], fs)
        with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(src) as zf:
            zf.extractall(tmp)
            shps = sorted(Path(tmp).rglob("*.shp"))
            if len(shps) != 1:
                raise ValueError(f"{fs['key']}: ZIP の中に Shapefile が {len(shps)} 個あります")
            g = gpd.read_file(shps[0])
        if g.crs is None or g.crs.to_epsg() != 6668:
            raise ValueError(f"{fs['key']}: 座標系が JGD2011 緯度経度（EPSG:6668）ではありません（{g.crs}）")
        missing = [c for c in BOUNDARY_COLUMNS if c not in g.columns]
        if missing:
            raise ValueError(f"{fs['key']}: 列 {missing} がありません（境界データの形が変わった可能性があります）")
        df = pd.DataFrame(g[list(BOUNDARY_COLUMNS)].rename(columns=BOUNDARY_COLUMNS))
        prefs = set(df["pref_code"])
        if prefs != {fs["key"][1:]}:
            raise ValueError(f"{fs['key']}: 都道府県コードが {sorted(prefs)} です")
        df["geometry"] = shapely.to_wkb(g.geometry.values, output_dimension=2)
        report[fs["key"]] = {"rows": len(df), "pop_2020": int(df["pop_2020"].sum()), "duplicated_key_code": int(df["key_code"].duplicated().sum())}
        frames.append(df)
    out = pd.concat(frames, ignore_index=True)
    print(f"  地物 {len(out):,}、令和2年の人口の合計 {int(out['pop_2020'].sum()):,}")
    return out, report


def load_boundaries(prefs: list[str] | None = None):
    """取り込んだ境界（data/processed）を GeoDataFrame にする。所属の決まらない地物（KEY_CODE が2桁）は除く。

    水面の地物（HCODE 8154）は残し、列 water に印を付ける（つなぎ方には使い、地図の形からは build_units で除く）。
    """
    gpd, shapely = _geo()
    f = paths.PROCESSED / f"{BOUNDARY}.parquet"
    if not f.exists():
        raise SystemExit(f"{f.relative_to(paths.ROOT)} がありません。先に chiiki-od fetch {BOUNDARY} --from-dir <フォルダ> と convert を実行してください")
    df = pd.read_parquet(f, filters=[("pref_code", "in", prefs)] if prefs else None)
    df = df[df["key_code"].str.len() > 2]
    g = gpd.GeoDataFrame(
        {"KEY_CODE": df["key_code"].to_numpy(), "S_NAME": df["s_name"].to_numpy(), "CITY_NAME": df["city_name"].to_numpy(),
         "code5": (df["pref_code"] + df["city"]).to_numpy(), "JINKO": df["pop_2020"].astype("int64").to_numpy(),
         "water": (df["hcode"].astype("int64") == WATER_HCODE).to_numpy()},
        geometry=shapely.from_wkb(df["geometry"].to_numpy()), crs=CRS)
    return g.reset_index(drop=True)


def read_r7(prefs: list[str] | None = None) -> pd.DataFrame:
    """令和7年の小地域集計（第3表の総数・第6-1表の区分）を、地区ごとの1行にする。"""
    age = pd.read_parquet(paths.PROCESSED / "census_r7_small_area_age.parquet")
    hh = pd.read_parquet(paths.PROCESSED / "census_r7_small_area_households.parquet")
    if prefs:
        age, hh = age[age["pref_code"].isin(prefs)], hh[hh["pref_code"].isin(prefs)]
    keep = ["key_code", "pref_code", "municipality_code", "small_area_code", "level", "secret", "secret_to",
            "pref_name", "city_group_name", "municipality_name", "oaza_name", "aza_name"]
    r = age[age["category"] == "total"][keep + list(AGE_COLS)].rename(columns=AGE_COLS)
    h = hh[hh["category"] == "all"][["key_code", *HH_COLS]].rename(columns=HH_COLS)
    r = r.merge(h, on="key_code", how="left", validate="one_to_one")
    for cat, col in HH_CAT_COLS.items():
        c = hh[hh["category"] == cat][["key_code", "households"]].rename(columns={"households": col})
        r = r.merge(c, on="key_code", how="left", validate="one_to_one")
    r["key9"] = r["key_code"].str[:9]
    aza = r["aza_name"].fillna("-")
    r["area_name"] = np.where(r["level"].eq(4) & aza.ne("-"), r["oaza_name"].fillna("") + aza, r["oaza_name"].fillna(""))
    return r.reset_index(drop=True)


# ---- つなぐ -----------------------------------------------------------------------------------------------------


def _kanji_to_digits(m: re.Match) -> str:
    t = m.group(0)
    if "十" not in t and "百" not in t:  # 一四 → 14（桁ごとの書き方）
        return "".join(KANJI_DIGIT[c] for c in t)
    n, cur = 0, 0
    for c in t:  # 十四 → 14、百二十 → 120
        if c in KANJI_DIGIT:
            cur = int(KANJI_DIGIT[c])
        else:
            n += (cur or 1) * (100 if c == "百" else 10)
            cur = 0
    return str(n + cur)


def norm(s) -> str:
    """名前を比べるための形：NFKC、空白なし、先頭の「大字」「字」なし、ヶ→ケ、漢数字→数字。仮の名前（町丁字コード…の計）は空。"""
    if not isinstance(s, str):
        return ""
    s = unicodedata.normalize("NFKC", s).replace(" ", "").replace("　", "")
    if PLACEHOLDER.match(s):
        return ""
    s = re.sub(r"^(大字|字)", "", s).replace("ヶ", "ケ").replace("ヵ", "カ")
    return KANJI_NUM.sub(_kanji_to_digits, s)


def consistent(poly_name: str, group_name: str) -> bool:
    """令和2年の境界の名前と令和7年の大字の名前が食い違わないか（どちらかが空、またはどちらかがもう一方を含む）。"""
    return not poly_name or not group_name or group_name in poly_name or poly_name in group_name


def match(g, r7: pd.DataFrame) -> tuple[pd.Series, dict[str, str], pd.DataFrame]:
    """令和2年の境界の地物ごとに、令和7年のどの地区（1つか、まとめた複数）の値を当てるかを決める。

    戻り値：(地物ごとの unit。令和7年の地区コードを「+」でつないだもの, unit ごとのつなぎ方, 境界につながらなかった令和7年の大字)
    """
    r2codes = set(g["code5"])
    b = pd.DataFrame({"KEY_CODE": g["KEY_CODE"].to_numpy(), "key9": g["KEY_CODE"].str[:9].to_numpy(),
                      "name": g["S_NAME"].map(norm).to_numpy(), "code5": g["code5"].to_numpy()})
    r7codes = set(r7["municipality_code"])
    city = g["CITY_NAME"].fillna("").str.extract(WARD_CITY, expand=False).fillna("").to_numpy()
    b["scope"] = np.where(b["code5"].isin(r7codes), b["code5"], city)
    groups = r7[r7["level"].isin([2, 3])].set_index("key9")
    groups = groups.assign(name=groups["oaza_name"].map(norm),
                           scope=np.where(groups["municipality_code"].isin(r2codes), groups["municipality_code"],
                                          groups["city_group_name"].fillna("")))
    leaves = r7[r7["level"].isin([2, 4])]
    r7_by9 = leaves.groupby("key9")["key_code"].agg(frozenset).to_dict()
    pos_by9 = b.groupby("key9").indices
    keys = b["KEY_CODE"].to_numpy()
    names = b["name"].to_numpy()
    unit = np.full(len(b), None, dtype=object)
    method: dict[str, str] = {}
    gname = groups["name"].to_dict()

    # 1. 町丁字のコード：大字の中の町丁字のコードの集まりが同じで、名前も食い違わない
    for k9, pos in pos_by9.items():
        r7keys = r7_by9.get(k9)
        if r7keys is None or frozenset(keys[pos]) != r7keys:
            continue
        if not all(consistent(names[p], gname.get(k9, "")) for p in pos):
            continue
        unit[pos] = keys[pos]
        for k in r7keys:
            method[k] = "コード"
    # 2. 大字のコード（名前が食い違わないもの）→ 名前（令和7年の大字の名前が、境界の名前の頭にあるもの。長いほうを優先）
    #    1. で町丁字ごとにつないだ大字は使わない（大字の計と町丁字を二重に数えないため）
    done9 = {k[:9] for k in method}
    free = groups[~groups.index.isin(done9)]
    by_scope = {sc: grp for sc, grp in free[free["name"] != ""].groupby("scope")}
    for p in np.flatnonzero(pd.isna(unit)):
        k9 = b.at[p, "key9"]
        if k9 in free.index and consistent(names[p], gname[k9]):
            unit[p] = k9
            method.setdefault(k9, "大字のコード")
            continue
        cand = by_scope.get(b.at[p, "scope"])
        if cand is None or not names[p]:
            continue
        hit = cand[[names[p].startswith(n) for n in cand["name"]]]
        if len(hit):
            longest = hit["name"].str.len().max()
            u = "+".join(sorted(hit.index[hit["name"].str.len() == longest]))
            unit[p] = u
            method.setdefault(u, "名前")
    # 3. 境界につながらなかった令和7年の大字のうち、同じ名前の大字がほかの地物にあるもの（住居表示で分かれた町など）は、その地物にまとめる
    unit = _merge_overlaps(pd.Series(unit, index=g.index, dtype=object), method)
    used = set()
    for u in unit.dropna().unique():
        used.update(u.split("+"))
    used9 = {k[:9] for k in used}
    unmatched = []
    for k9 in [k for k in groups.index if k not in used9]:
        nm, sc = gname[k9], groups.at[k9, "scope"]
        if not nm:
            unmatched.append(k9)
            continue
        same = [u for u in unit.dropna().unique()
                if any(k[:9] != k9 and gname.get(k[:9]) == nm and groups.at[k[:9], "scope"] == sc for k in u.split("+"))]
        if len(same) == 1:
            new = "+".join(sorted([*same[0].split("+"), k9]))
            unit[unit == same[0]] = new
            method[new] = "名前（令和7年の地区をまとめた）"
        else:
            unmatched.append(k9)
    unit = _merge_overlaps(unit, method)
    um = groups.loc[unmatched].reset_index()
    return unit, method, um


def _merge_overlaps(unit: pd.Series, method: dict[str, str]) -> pd.Series:
    """同じ令和7年の地区が2つの地物に入らないよう、地区を共有する地物を1つにまとめる（二重に数えない）。"""
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    units = list(unit.dropna().unique())
    for u in units:
        ks = u.split("+")
        for k in ks[1:]:
            parent[find(k)] = find(ks[0])
    comp: dict[str, set[str]] = {}
    for u in units:
        for k in u.split("+"):
            comp.setdefault(find(k), set()).add(k)
    rename = {}
    for u in units:
        new = "+".join(sorted(comp[find(u.split("+")[0])]))
        if new != u:
            rename[u] = new
            method[new] = "名前（令和7年の地区をまとめた）" if "+" in new else method.get(u, "")
    return unit.map(lambda x: rename.get(x, x) if isinstance(x, str) else x)


# ---- 地物と値 ---------------------------------------------------------------------------------------------------


def build_units(g, unit: pd.Series, method: dict[str, str], r7: pd.DataFrame):
    """地物（unit）ごとに形をまとめ、令和7年の値（unit の地区の合計）と割合を付ける。"""
    gpd, _ = _geo()
    vals = r7.set_index("key_code")
    secret = vals["secret"].eq("秘匿地域").fillna(False)
    unit = unit.copy()
    member_of: dict[str, str] = {}
    for u in unit.dropna().unique():
        for k in u.split("+"):
            member_of[k] = u
    # 秘匿の地区：値は合算先に含まれる。合算先がほかの地物にあれば、秘匿の地区の形をその地物に足す
    remap, merged_into, note = {}, {}, {}
    for u in unit.dropna().unique():
        ks = u.split("+")
        if not all(secret.get(k, False) for k in ks):
            continue
        k = ks[0]
        tgt = vals.at[k, "municipality_code"] + vals.at[k, "secret_to"]
        tu = member_of.get(tgt)
        if tu is not None and tu != u:
            remap[u] = tu
            merged_into.setdefault(tu, []).append(u)
        else:
            lv = vals.at[tgt, "level"] if tgt in vals.index else None
            where = "大字の計" if lv == 3 else "ほかの地区"
            tname = vals.at[tgt, "area_name"] if tgt in vals.index else tgt
            note[u] = f"秘匿（値は{where}「{tname}」に含まれる）"
    unit = unit.map(lambda x: remap.get(x, x) if isinstance(x, str) else x)
    nomatch = unit.isna()
    unit[nomatch] = "R2:" + g.loc[nomatch, "KEY_CODE"]
    gg = g[["KEY_CODE", "S_NAME", "code5", "JINKO", "geometry"]].copy()
    gg["water"] = g["water"].to_numpy() if "water" in g.columns else False
    gg["unit"] = unit.to_numpy()
    agg = gg.dissolve(by="unit", aggfunc={"KEY_CODE": lambda x: ";".join(sorted(set(x))), "S_NAME": "first",
                                          "code5": "first", "JINKO": "sum", "water": "all"}).reset_index()
    # 地図の形は陸の地物だけ（水面の部分を除く）。水面だけの地物は水面の形のまま残し、unit_level を「水面」にする（サイトには描かない）
    land = gg[~gg["water"]]
    if len(land) < len(gg):
        land_geom = land.dissolve(by="unit").geometry
        has_land = agg["unit"].isin(land_geom.index).to_numpy()
        agg.loc[has_land, "geometry"] = land_geom.reindex(agg.loc[has_land, "unit"]).to_numpy()
    agg = agg.rename(columns={"KEY_CODE": "r2_key_codes", "S_NAME": "r2_name", "JINKO": "r2_pop_2020"})
    # 値：unit の地区（秘匿でないもの）の合計
    mem = agg[["unit"]].assign(key=agg["unit"].str.split("+")).explode("key")
    mem = mem[mem["key"].isin(vals.index)]
    mem = mem.join(vals[["municipality_code", "municipality_name", "area_name", *COUNT_COLS]], on="key")
    mem.loc[mem["key"].map(secret).fillna(False).to_numpy(), COUNT_COLS] = np.nan
    sums = mem.groupby("unit")[COUNT_COLS].sum(min_count=1)
    first = mem.groupby("unit").agg(municipality_code=("municipality_code", "first"),
                                    municipality_name=("municipality_name", "first"),
                                    area_name=("area_name", lambda x: "・".join(dict.fromkeys(x))))
    out = agg.merge(first, left_on="unit", right_index=True, how="left").merge(sums, left_on="unit", right_index=True, how="left")
    out["pref_code"] = out["code5"].str[:2]
    out["municipality_code"] = out["municipality_code"].fillna(out["code5"])
    out["match"] = out["unit"].map(method).fillna("").astype(object)
    out["merged_secret"] = out["unit"].map({u: ";".join(sorted(ks)) for u, ks in merged_into.items()}).astype(object)
    out["note"] = out["unit"].map(note).astype(object)
    is_r2 = out["unit"].str.startswith("R2:")
    is_secret = out["unit"].isin(note.keys())
    out.loc[is_r2, "match"] = "なし"
    out.loc[is_r2, "note"] = "令和7年の地区とつながらない（令和2年の境界だけ）"
    out["unit_level"] = np.select(
        [out["water"].astype(bool), is_r2, is_secret, out["match"].eq("コード"), out["unit"].str.contains("+", regex=False), out["match"].ne("")],
        ["水面", "令和7年の値なし", "秘匿", "町丁字", "複数の地区をまとめた", "大字"], default="")
    out["known_age"] = out["pop_total"] - out["age_unknown"]
    for col, m in METRICS.items():
        d = out[m["denominator"]].astype("float")
        out[col] = (out[m["numerator"]].astype("float") / d.where(d > 0) * 100).round(1)
    out = out.rename(columns={"unit": "code"})
    cols = ["code", "unit_level", "match", "pref_code", "municipality_code", "municipality_name", "area_name",
            *COUNT_COLS, *METRICS, "merged_secret", "note", "r2_key_codes", "r2_name", "r2_pop_2020", "geometry"]
    return gpd.GeoDataFrame(out[cols], geometry="geometry", crs=g.crs).sort_values("code").reset_index(drop=True)


def on_map(units):
    """地図に描く地物（水面だけの地物を除く）。"""
    return units[units["unit_level"] != "水面"]


def summary(units, r7: pd.DataFrame) -> pd.DataFrame:
    """市区町村ごとに、地図の地物の値の合計が、令和7年の市区町村の値の何％か。"""
    muni = r7[r7["level"] == 1].set_index("municipality_code")[["pref_code", "municipality_name", "pop_total", "households"]]
    s = on_map(units).groupby("municipality_code")[["pop_total", "households"]].sum(min_count=1)
    out = muni.join(s, rsuffix="_on_map")
    for c in ("pop_total", "households"):
        out[f"{c}_on_map_pct"] = (out[f"{c}_on_map"] / out[c] * 100).round(2)
    return out.reset_index()


# ---- サイト用の TopoJSON ------------------------------------------------------------------------------------


def topology(geoms: list, ids: list[str], groups: list[str], quantization: int = QUANTIZATION,
             simplify_deg: float = 0.0) -> dict:
    """（Multi）Polygon の並びを TopoJSON にする（地物の id は ids）。隣どうしで同じ点の並びになっている境界線は1本の弧として共有する。

    simplify_deg（度）：弧ごとに Douglas-Peucker で単純化する（弧の両端は残すので、隣どうしの境界はずれない）。
    groups（地物ごとの市区町村コード）が違う地物の間の弧と、外周の弧は、層 municipality_lines（MultiLineString）にも入れる。
    """
    _, shapely = _geo()
    x0, y0, x1, y1 = shapely.total_bounds(np.asarray(geoms, dtype=object))
    kx = (quantization - 1) / ((x1 - x0) or 1)
    ky = (quantization - 1) / ((y1 - y0) or 1)

    def q_ring(coords) -> list[tuple[int, int]]:
        pts = [(round((x - x0) * kx), round((y - y0) * ky)) for x, y in coords]
        out = [pts[0]]
        for p in pts[1:]:
            if p != out[-1]:
                out.append(p)
        if out[0] != out[-1]:
            out.append(out[0])
        return out if len(out) >= 4 else []

    polys_of = []
    for gm in geoms:
        parts = list(gm.geoms) if gm.geom_type == "MultiPolygon" else [gm] if gm.geom_type == "Polygon" else []
        polys = []
        for p in parts:
            rings = [q_ring(p.exterior.coords), *[q_ring(r.coords) for r in p.interiors]]
            if rings[0]:
                polys.append([r for r in rings if r])
        polys_of.append(polys)
    # 分かれ目（3つ以上の地物が接する点など）：同じ点の前後の点の組が、輪によって違う点
    seen: dict[tuple, tuple] = {}
    junction: set[tuple] = set()
    for polys in polys_of:
        for rings in polys:
            for r in rings:
                n = len(r) - 1
                for i in range(n):
                    a, p, c = r[i - 1], r[i], r[i + 1]
                    pair = (a, c) if a <= c else (c, a)
                    s = seen.get(p)
                    if s is None:
                        seen[p] = pair
                    elif s != pair:
                        junction.add(p)
    arcs: list[list[tuple]] = []
    index: dict[tuple, int] = {}
    users: list[set[int]] = []

    def arc_id(seg: tuple, fid: int) -> int:
        if seg in index:
            i = index[seg]
        elif seg[::-1] in index:
            i = ~index[seg[::-1]]
        else:
            i = len(arcs)
            index[seg] = i
            arcs.append(list(seg))
            users.append(set())
        users[i if i >= 0 else ~i].add(fid)
        return i

    def ring_arcs(r: list, fid: int) -> list[int]:
        body = r[:-1]
        cut = [i for i, p in enumerate(body) if p in junction]
        if not cut:  # 分かれ目のない輪：いちばん小さい点から始める（逆向きの同じ輪は、逆にたどった同じ弧になる）
            k = body.index(min(body))
            return [arc_id(tuple(body[k:] + body[:k] + [body[k]]), fid)]
        k = cut[0]
        rot = body[k:] + body[:k] + [body[k]]
        cut = [i for i, p in enumerate(rot) if p in junction]
        return [arc_id(tuple(rot[a:b + 1]), fid) for a, b in zip(cut[:-1], cut[1:], strict=True)]

    geometries = []
    for fid, (polys, gid) in enumerate(zip(polys_of, ids, strict=True)):
        pr = {"id": gid}
        ga = [[ring_arcs(r, fid) for r in rings] for rings in polys]
        if not ga:
            geometries.append({"type": None, **pr})
        elif len(ga) == 1:
            geometries.append({"type": "Polygon", "arcs": ga[0], **pr})
        else:
            geometries.append({"type": "MultiPolygon", "arcs": ga, **pr})
    lines = [[i] for i, us in enumerate(users) if len({groups[f] for f in us}) > 1 or len(us) == 1]
    if simplify_deg > 0:
        tol = simplify_deg * min(kx, ky)
        lens = np.array([len(a) for a in arcs])
        lines_geom = shapely.linestrings(np.concatenate([np.asarray(a, dtype=float) for a in arcs]), indices=np.repeat(np.arange(len(arcs)), lens))
        simple = shapely.simplify(lines_geom, tol, preserve_topology=False)
        for i, ln in enumerate(simple):
            pts = [(int(x), int(y)) for x, y in shapely.get_coordinates(ln)]
            closed = arcs[i][0] == arcs[i][-1]
            if len(pts) >= (4 if closed else 2):  # 輪がつぶれるときは元のまま
                arcs[i] = pts
    enc = []
    for a in arcs:
        out, px, py = [], 0, 0
        for x, y in a:
            out.append([x - px, y - py])
            px, py = x, y
        enc.append(out)
    return {
        "type": "Topology",
        "transform": {"scale": [1 / kx, 1 / ky], "translate": [float(x0), float(y0)]},
        "bbox": [float(x0), float(y0), float(x1), float(y1)],
        "objects": {"areas": {"type": "GeometryCollection", "geometries": geometries},
                    "municipality_lines": {"type": "MultiLineString", "arcs": lines}},
        "arcs": enc,
    }


def site_files(units, pref: str, out_dir: Path) -> dict:
    """都道府県ごとの TopoJSON（形と地物のコード＝id）と、値の CSV（code で TopoJSON とつながる）を書く。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    units = on_map(units).reset_index(drop=True)
    topo = topology(list(units.geometry.values), list(units["code"]), list(units["municipality_code"]), simplify_deg=SIMPLIFY_DEG)
    topo_path = out_dir / f"{pref}.topo.json"
    topo_path.write_text(json.dumps(topo, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    csv_path = out_dir / f"{pref}.csv"
    t = pd.DataFrame(units.drop(columns="geometry"))[SITE_COLUMNS]
    t.to_csv(csv_path, index=False, encoding="utf-8-sig", lineterminator="\n")
    return {"topo": f"{SITE_DIR}/{topo_path.name}", "csv": f"{SITE_DIR}/{csv_path.name}",
            "bytes": topo_path.stat().st_size + csv_path.stat().st_size, "bbox": topo["bbox"]}


# ---- 手元用の地図ファイル ---------------------------------------------------------------------------------------


def denominator_zero(units, metric: str) -> pd.Series:
    """値がないうち、分母が0（対象の人がいない）の地物。秘匿・令和2年の境界だけの地物は含めない。"""
    den = METRICS[metric]["denominator"]
    d = units["pop_total"] - units["age_unknown"].fillna(0) if den == "known_age" else units[den]
    return d.eq(0).fillna(False) & ~units["unit_level"].isin(["秘匿", "令和7年の値なし"])


def png(units, outlines, path: Path, title: str) -> None:
    """確認用の画像（高齢化率と、65歳以上のうち一人暮らしの割合）。"""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import BoundaryNorm, ListedColormap
    from matplotlib.patches import Patch

    gpd, _ = _geo()
    plt.rcParams["font.family"] = ["Noto Sans CJK JP", "Noto Sans CJK TC", "IPAexGothic", "Yu Gothic", "sans-serif"]
    fig, axes = plt.subplots(1, 2, figsize=(16, 9.4), dpi=110)
    colors = ["#f7fbff", "#deebf7", "#c6dbef", "#9ecae1", "#6baed6", "#3182bd", "#08519c", "#08306b"]
    gray_zero, gray_na = "#ebebe7", "#a3a39d"  # 分母が0（対象の人がいない）／値なし（秘匿・令和2年の境界だけ など）
    for ax, col in zip(axes, ("aging_rate", "alone_pct"), strict=True):
        br = METRICS[col]["breaks"]
        cmap = ListedColormap(colors)
        normb = BoundaryNorm([-1e9, *br, 1e9], cmap.N)
        zero = denominator_zero(units, col)
        units[units[col].isna() & zero].plot(ax=ax, color=gray_zero, linewidth=0)
        units[units[col].isna() & ~zero].plot(ax=ax, color=gray_na, linewidth=0)
        units[units[col].notna()].plot(ax=ax, column=col, cmap=cmap, norm=normb, linewidth=0)
        # 市区町村の境界：白い縁取りの上に黒い線（サイトの地図と同じ。濃い青の地区でも見えるように）
        outlines.boundary.plot(ax=ax, color="#ffffff", linewidth=1.0)
        outlines.boundary.plot(ax=ax, color="#1a1a1a", linewidth=0.35)
        ax.set_axis_off()
        ax.set_title(f"{METRICS[col]['label']}（{METRICS[col]['description']}）", fontsize=11)
        labels = [f"{br[0]}％未満"] + [f"{a}〜{b}％" for a, b in zip(br[:-1], br[1:], strict=True)] + [f"{br[-1]}％以上"]
        handles = [Patch(color=c, label=lab) for c, lab in zip(colors, labels, strict=True)] + [
            Patch(color=gray_zero, label="分母が0（人口0の工業地帯・山林など）"), Patch(color=gray_na, label="値なし（秘匿・令和2年の境界だけ など）")]
        ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, 0.0), ncol=5, fontsize=8, frameon=False)
    # 遠くの離島で本土が小さくならないよう、いちばん広い陸地と、人口の1％以上がいる島だけが入る範囲を表示する
    whole = outlines.union_all()
    parts = gpd.GeoDataFrame(geometry=list(getattr(whole, "geoms", [whole])), crs=units.crs)
    pts = gpd.GeoDataFrame({"w": units["pop_total"].fillna(0).to_numpy()}, geometry=units.geometry.representative_point(), crs=units.crs)
    pw = gpd.sjoin(pts, parts, predicate="within").groupby("index_right")["w"].sum()
    share = pw.reindex(parts.index, fill_value=0) / max(pts["w"].sum(), 1)
    area = parts.to_crs("EPSG:6933").area
    keep = parts[(share >= 0.01) | (area == area.max())]
    x0, y0, x1, y1 = keep.total_bounds
    pad = 0.03 * max(x1 - x0, y1 - y0)
    tb = units.total_bounds
    if x0 - pad > tb[0] or y0 - pad > tb[1] or x1 + pad < tb[2] or y1 + pad < tb[3]:
        title += "（人口の少ない離島などの一部は画像の外）"
    for ax in axes:
        ax.set_xlim(x0 - pad, x1 + pad)
        ax.set_ylim(y0 - pad, y1 + pad)
    fig.suptitle(title, fontsize=14)
    fig.text(0.01, 0.01, "出典：総務省統計局「令和7年国勢調査 小地域集計」（第3表・第6-1表）、政府統計の総合窓口（e-Stat）「令和2年国勢調査 小地域（町丁・字等）境界データ」を加工して作成。"
             "令和7年の値を令和2年の境界に当てたもの。人口の少ない地区は値が大きく動く。", fontsize=8)
    fig.tight_layout(rect=(0, 0.04, 1, 0.96))
    fig.savefig(path)
    plt.close(fig)


def gpkg_readme() -> str:
    cols = "\n".join(f"- `{k}`：{v}" for k, v in COLUMN_LABELS.items())
    cav = "\n".join(f"- {c}" for c in CAVEATS)
    return (f"# 令和7年国勢調査 小地域の地図（chiiki-od small-area-map が作ったファイル）\n\n{__doc__}\n\n"
            f"## 層 areas の列\n\n{cols}\n\n## 注意\n\n{cav}\n\n"
            "出典：総務省統計局「令和7年国勢調査 小地域集計」（第3表・第6-1表）、政府統計の総合窓口（e-Stat）"
            "「令和2年国勢調査 小地域（町丁・字等）境界データ」を加工して作成\n")


# ---- まとめて作る ------------------------------------------------------------------------------------------------


def _sources() -> list[dict]:
    from . import specs

    out = []
    for ds_id in ("census_r7_small_area_age", "census_r7_small_area_households", BOUNDARY):
        ds = specs.load_dataset(ds_id)
        man = manifest.load(ds_id)
        out.append({"dataset": ds_id, "name": ds.get("name", ds_id), "attribution": ds["license"]["attribution"],
                    "converted_at": (man.get("output") or {}).get("converted_at")})
    return out


def build(prefs: list[str] | None = None, site: bool = True, gpkg_dir: Path | None = None, make_png: bool = False) -> dict:
    """都道府県ごとにつないで、サイト用のファイル（site/small_area/）と、手元用の GeoPackage・画像を作る。"""
    prefs = [f"{int(p):02d}" for p in prefs] if prefs else None
    r7_all = read_r7(prefs)
    site_dir = paths.SITE / SITE_DIR
    idx_path = site_dir / "index.json"
    old = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.exists() else {}
    entries = dict(old.get("prefectures", {})) if prefs else {}
    summaries, unmatched = [], []
    for pref in sorted(r7_all["pref_code"].unique()):
        r7 = r7_all[r7_all["pref_code"] == pref].reset_index(drop=True)
        g = load_boundaries([pref])
        unit, method, um = match(g, r7)
        units = build_units(g, unit, method, r7)
        summ = summary(units, r7)
        water = units[units["unit_level"] == "水面"]
        summaries.append(summ)
        unmatched.append(um)
        tot = summ[["pop_total", "pop_total_on_map", "households", "households_on_map"]].sum()
        entry = {
            "name": r7["pref_name"].iat[0], "features": len(on_map(units)),
            "unit_level": {k: int(v) for k, v in on_map(units)["unit_level"].value_counts().items()},
            "water": {"features": len(water), "pop_total": int(water["pop_total"].fillna(0).sum())},
            "pop_on_map_pct": round(float(tot.pop_total_on_map / tot.pop_total * 100), 2),
            "households_on_map_pct": round(float(tot.households_on_map / tot.households * 100), 2),
            "unmatched": {"areas": len(um), "pop_total": int(um["pop_total"].sum()),
                          "list": [[r.municipality_name, r.oaza_name if isinstance(r.oaza_name, str) else "", int(r.pop_total) if pd.notna(r.pop_total) else None]
                                   for r in um.sort_values("pop_total", ascending=False).head(30).itertuples()]},
            "municipalities": [[c, n, round(float(p), 2) if pd.notna(p) else None] for c, n, p in
                               summ[["municipality_code", "municipality_name", "pop_total_on_map_pct"]].itertuples(index=False)],
        }
        if site:
            entry.update(site_files(units, pref, site_dir))
        entries[pref] = entry
        if gpkg_dir:
            gpkg_dir.mkdir(parents=True, exist_ok=True)
            f = gpkg_dir / f"r7_small_area_{pref}.gpkg"
            f.unlink(missing_ok=True)
            units.to_file(f, layer="areas", driver="GPKG")
            o = g.dissolve(by="code5", aggfunc={"CITY_NAME": "first"}).reset_index()
            o.to_file(f, layer="municipalities", driver="GPKG")
            if make_png:
                png(on_map(units), o, gpkg_dir / f"r7_small_area_{pref}.png", f"{entry['name']}：令和7年国勢調査 小地域（町丁・字等）")
        print(f"{pref} {entry['name']}: 地物 {len(units):,}、地図に載った人口 {entry['pop_on_map_pct']}％、境界なし {len(um)}", flush=True)
    if gpkg_dir:
        pd.concat(summaries).to_csv(gpkg_dir / "match_summary.csv", index=False, encoding="utf-8-sig")
        u = pd.concat(unmatched)
        u[["key9", "pref_name", "municipality_code", "municipality_name", "oaza_name", "level", "pop_total", "households"]].rename(
            columns={"key9": "key_code"}).to_csv(gpkg_dir / "unmatched_r7.csv", index=False, encoding="utf-8-sig")
        (gpkg_dir / "README.md").write_text(gpkg_readme(), encoding="utf-8")
    index = {
        "name": "町丁字の地図（令和7年国勢調査 小地域集計）",
        "generated_at": manifest.now(), "tool": f"chiiki-od {__version__}",
        "description": "令和7年国勢調査の小地域集計（町丁・字等）を、令和2年国勢調査の小地域境界につないだ地図。高齢者人口と世帯の割合を町丁字ごとに見る。",
        "as_of": "2025年10月1日（境界は2020年10月1日）",
        "metrics": {k: {kk: m[kk] for kk in ("label", "description", "breaks", "numerator", "denominator")} for k, m in METRICS.items()},
        "columns": {k: COLUMN_LABELS[k] for k in SITE_COLUMNS},
        "caveats": CAVEATS,
        "method": __doc__.split("出力（")[0].strip(),
        "sources": _sources(),
        "prefectures": dict(sorted(entries.items())),
    }
    if site:
        site_dir.mkdir(parents=True, exist_ok=True)
        idx_path.write_text(json.dumps(index, ensure_ascii=False, indent=1, default=_jsonable), encoding="utf-8")
    return index


def _jsonable(o):
    if o is pd.NA or o is None or (isinstance(o, float) and np.isnan(o)):
        return None
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return None if np.isnan(o) else float(o)
    raise TypeError(type(o))


def site_index() -> dict | None:
    """catalog.json に載せる要約（site/small_area/index.json があるとき）。"""
    f = paths.SITE / SITE_DIR / "index.json"
    if not f.exists():
        return None
    d = json.loads(f.read_text(encoding="utf-8"))
    return {"path": f"{SITE_DIR}/index.json", "name": d["name"], "generated_at": d["generated_at"],
            "prefectures": len(d["prefectures"])}


def check() -> list[str]:
    """site/small_area/ の食い違い（index.json にあるファイルがない、など）。"""
    f = paths.SITE / SITE_DIR / "index.json"
    if not f.exists():
        return []
    d = json.loads(f.read_text(encoding="utf-8"))
    errs = []
    for pref, e in d["prefectures"].items():
        for k in ("topo", "csv"):
            if k in e and not (paths.SITE / e[k]).exists():
                errs.append(f"site/{e[k]}（{pref}）がありません")
    listed = {Path(e[k]).name for e in d["prefectures"].values() for k in ("topo", "csv") if k in e} | {"index.json"}
    for p in (paths.SITE / SITE_DIR).iterdir():
        if p.name not in listed:
            errs.append(f"site/{SITE_DIR}/{p.name} は index.json に載っていません")
    return errs
