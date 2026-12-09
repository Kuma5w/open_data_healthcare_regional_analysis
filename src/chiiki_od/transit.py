"""駅・バス停の近くに住む人口（公共交通の徒歩圏）。

駅から800m、バス停から300m の円（直線距離）の中に住む人口を数える。運行本数は考えない（基準の版）。

- 駅：国土数値情報 鉄道データ（N02）の駅。駅はホームの位置を表す線で、その線から800m。鋼索鉄道（ケーブルカー）は除く
- バス停：国土数値情報 バス停留所（P11、2022年度）。デマンドバスと高速バスは入っていない（データの側で除かれている）
- 人口：令和2年国勢調査の基本単位区（街区・集落ほどの単位）の人口で、町丁字の中で人がどこに住んでいるかを決め、
  令和7年国勢調査の町丁字の人口（総数・65歳以上）を配る（chiiki-od transit-coverage）。

計算（都道府県ごと）
1. 駅・バス停の円を、都道府県の中心を通る横メルカトル図法（メートル）で作り、重なりを除いて1つの範囲にする
   （駅だけ、バス停だけ、どちらか、の3つ）。隣の都道府県の駅・バス停も、都道府県の範囲から1km以内なら入れる。
2. 基本単位区ごとに、範囲に入る面積の割合を出す。基本単位区の中では人が均等に住むとみなし、
   令和2年の人口 × 割合 を「範囲に住む人口（令和2年）」とする。
3. 基本単位区を、代表点がある令和2年の町丁字（境界データ）に入れ、町丁字の地図と同じつなぎ方
   （chiiki_od.small_area_map.match）で令和7年の町丁字（地区）にまとめる。
4. 地区ごとに 範囲に住む割合（令和2年）＝ Σ 範囲に住む人口 ÷ Σ 人口 を出し、令和7年の人口（総数・65歳以上）に掛ける。
   令和2年の人口が0の地区は面積の割合を使う。境界につながらない令和7年の地区（市区町村の人口と地区の合計の差）には、
   その市区町村全体の割合を使う。
"""

from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from . import paths

RAIL_M = 800
BUS_M = 300
TILE_M = 2000
NEAR_M = 1000  # 都道府県の範囲から、この距離の内側にある隣の都道府県の駅・バス停も使う
EXCLUDE_RAIL_CLASS = {13: "鋼索鉄道（ケーブルカー）"}
RAIL = "ksj_rail_stations_n02_2025"
BUS = "ksj_bus_stops_p11_2022"
CRS = "EPSG:6668"


def _geo():
    try:
        import geopandas as gpd
        import shapely
    except ImportError as e:  # pragma: no cover
        raise SystemExit('駅・バス停の近接人口には geopandas と pyogrio が要ります：pip install -e ".[geo]"') from e
    return gpd, shapely


# ---- 取り込み（chiiki-od convert） --------------------------------------------------------------------------

RAIL_COLUMNS = {"N02_001": "rail_class", "N02_002": "operator_class", "N02_003": "line", "N02_004": "operator",
                "N02_005": "station", "N02_005c": "station_code", "N02_005g": "group_code"}


def parse_rail_dataset(ds: dict) -> tuple[pd.DataFrame, dict]:
    """国土数値情報 鉄道データ（N02）の駅（GeoJSON）。形は WKB（JGD2011 緯度経度）で列 geometry に入れる。"""
    from .fetch import raw_path

    gpd, shapely = _geo()
    (fs,) = ds["files"]
    g = gpd.read_file(raw_path(ds["id"], fs))
    _check_crs(g, fs["key"])
    missing = [c for c in RAIL_COLUMNS if c not in g.columns]
    if missing:
        raise ValueError(f"{fs['key']}: 列 {missing} がありません（鉄道データの形が変わった可能性があります）")
    df = pd.DataFrame(g[list(RAIL_COLUMNS)].rename(columns=RAIL_COLUMNS))
    for c in ("rail_class", "operator_class"):
        df[c] = pd.to_numeric(df[c]).astype("int64")
    df["geometry"] = shapely.to_wkb(g.geometry.values, output_dimension=2)
    report = {fs["key"]: {"rows": len(df), "rail_class": {int(k): int(v) for k, v in df["rail_class"].value_counts().sort_index().items()},
                          "geom_type": {k: int(v) for k, v in g.geom_type.value_counts().items()}}}
    print(f"  駅 {len(df):,}（鉄道区分 {report[fs['key']]['rail_class']}）")
    return df, report


def parse_bus_dataset(ds: dict) -> tuple[pd.DataFrame, dict]:
    """国土数値情報 バス停留所（P11、都道府県ごとの ZIP の中の GeoJSON）。"""
    from .fetch import raw_path

    gpd, shapely = _geo()
    frames, report = [], {}
    for fs in ds["files"]:
        with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(raw_path(ds["id"], fs)) as zf:
            zf.extractall(tmp)
            found = sorted(Path(tmp).rglob("*.geojson"))
            if len(found) != 1:
                raise ValueError(f"{fs['key']}: ZIP の中に GeoJSON が {len(found)} 個あります")
            g = gpd.read_file(found[0])
        _check_crs(g, fs["key"])
        routes = [c for c in g.columns if c.startswith("P11_003_")]
        kinds = [c for c in g.columns if c.startswith("P11_004_")]
        if "P11_001" not in g.columns or not routes or not kinds:
            raise ValueError(f"{fs['key']}: バス停留所の列（P11_001・P11_003_xx・P11_004_xx）がありません")
        df = pd.DataFrame({"pref_code": fs["key"][1:], "name": g["P11_001"].astype("string"),
                           "operator": g["P11_002"].astype("string")})
        df["routes"] = g[routes].apply(lambda r: "／".join(str(x) for x in r if isinstance(x, str) and x), axis=1).astype("string")
        df["bus_classes"] = g[kinds].apply(
            lambda r: ",".join(sorted({c for x in r if isinstance(x, str) for c in x.split(",") if c})), axis=1).astype("string")
        df["geometry"] = shapely.to_wkb(g.geometry.values, output_dimension=2)
        report[fs["key"]] = {"rows": len(df), "geom_type": {k: int(v) for k, v in g.geom_type.value_counts().items()}}
        frames.append(df)
    out = pd.concat(frames, ignore_index=True)
    print(f"  バス停 {len(out):,}")
    return out, report


KB_COLUMNS = {"KEY_CODE": "key_code", "PREF": "pref_code", "CITY": "city", "KIHON1": "kihon1", "KIHON2": "kihon2",
              "S_NAME": "s_name", "HCODE": "hcode", "JINKO": "pop_2020", "SETAI": "households_2020"}


def parse_basic_unit_dataset(ds: dict) -> tuple[pd.DataFrame, dict]:
    """令和2年国勢調査 基本単位区の境界（市区町村ごとの Shapefile の ZIP）を1つの表にする。形は WKB。"""
    import pyogrio

    from .fetch import raw_path

    _, shapely = _geo()
    frames, report = [], {}
    for fs in ds["files"]:
        src = raw_path(ds["id"], fs)
        g = pyogrio.read_dataframe(f"zip://{src}", columns=list(KB_COLUMNS))
        _check_crs(g, fs["key"])
        df = pd.DataFrame(g[list(KB_COLUMNS)].rename(columns=KB_COLUMNS))
        code5 = set(df["pref_code"] + df["city"])
        if code5 != {fs["key"][1:]}:
            raise ValueError(f"{fs['key']}: 市区町村コードが {sorted(code5)} です")
        for c in ("hcode", "pop_2020", "households_2020"):
            df[c] = pd.to_numeric(df[c]).astype("int64")
        df["geometry"] = shapely.to_wkb(g.geometry.values, output_dimension=2)
        report[fs["key"]] = {"rows": len(df), "pop_2020": int(df["pop_2020"].sum()),
                             "duplicated_key_code": int(df["key_code"].duplicated().sum())}
        frames.append(df)
    out = pd.concat(frames, ignore_index=True)
    print(f"  基本単位区 {len(out):,}、令和2年の人口の合計 {int(out['pop_2020'].sum()):,}")
    return out, report


def _check_crs(g, key: str) -> None:
    if g.crs is None or g.crs.to_epsg() != 6668:
        raise ValueError(f"{key}: 座標系が JGD2011 緯度経度（EPSG:6668）ではありません（{g.crs}）")


# ---- 読み込み -----------------------------------------------------------------------------------------------

def _read_geo(dataset_id: str, columns: list[str] | None = None):
    gpd, shapely = _geo()
    f = paths.PROCESSED / f"{dataset_id}.parquet"
    if not f.exists():
        raise SystemExit(f"{f.relative_to(paths.ROOT)} がありません。先に chiiki-od fetch {dataset_id} --from-dir <フォルダ> と convert を実行してください")
    df = pd.read_parquet(f, columns=columns)
    return gpd.GeoDataFrame(df.drop(columns="geometry"), geometry=shapely.from_wkb(df["geometry"].to_numpy()), crs=CRS)


def load_stations():
    """駅（鋼索鉄道を除く）。"""
    g = _read_geo(RAIL)
    return g[~g["rail_class"].isin(list(EXCLUDE_RAIL_CLASS))].reset_index(drop=True)


def load_bus_stops():
    return _read_geo(BUS)


# ---- 範囲と面積 ---------------------------------------------------------------------------------------------

def local_crs(lon0: float) -> str:
    """経度 lon0 を中心にした横メルカトル図法（メートル、縮尺係数1）。都道府県の広さなら距離の誤差は0.3％未満。"""
    return f"+proj=tmerc +lat_0=0 +lon_0={lon0:.5f} +k=1 +x_0=0 +y_0=0 +ellps=GRS80 +units=m +no_defs"


def zone_parts(geoms: np.ndarray, distance: float, tile: float = TILE_M) -> np.ndarray:
    """点・線から distance（m）の範囲を、重なりを除いて、tile（m）四方の格子で切った小さな多角形の配列にする。

    格子で切っておくと、面積を出すときに巨大な多角形と交わりを取らずに済む（どの部分も重ならない）。
    """
    _, shapely = _geo()
    if len(geoms) == 0:
        return np.array([], dtype=object)
    bufs = shapely.buffer(geoms, distance, quad_segs=32)
    xmin, ymin, xmax, ymax = shapely.total_bounds(bufs)
    xs = np.arange(np.floor(xmin / tile) * tile, xmax + tile, tile)
    ys = np.arange(np.floor(ymin / tile) * tile, ymax + tile, tile)
    gx, gy = np.meshgrid(xs[:-1], ys[:-1])
    cells = shapely.box(gx.ravel(), gy.ravel(), gx.ravel() + tile, gy.ravel() + tile)
    tree = shapely.STRtree(bufs)
    ci, bi = tree.query(cells, predicate="intersects")
    parts = []
    if len(ci):
        order = np.argsort(ci, kind="stable")
        ci, bi = ci[order], bi[order]
        starts = np.flatnonzero(np.r_[True, ci[1:] != ci[:-1]])
        ends = np.r_[starts[1:], len(ci)]
        for s, e in zip(starts, ends, strict=True):
            u = shapely.union_all(bufs[bi[s:e]])
            p = shapely.intersection(u, cells[ci[s]])
            if not shapely.is_empty(p):
                parts.append(p)
    arr = shapely.get_parts(np.array(parts, dtype=object)) if parts else np.array([], dtype=object)
    return arr[shapely.area(arr) > 0] if len(arr) else arr


def covered_area(polys: np.ndarray, parts: np.ndarray) -> np.ndarray:
    """多角形ごとに、範囲（zone_parts）に入る面積（m²）。"""
    _, shapely = _geo()
    out = np.zeros(len(polys))
    if len(polys) == 0 or len(parts) == 0:
        return out
    tree = shapely.STRtree(parts)
    pi, zi = tree.query(polys, predicate="intersects")
    if len(pi):
        a = shapely.area(shapely.intersection(polys[pi], parts[zi]))
        out += np.bincount(pi, weights=a, minlength=len(polys))
    return np.minimum(out, shapely.area(polys))


def coverage(polys, stations, stops) -> pd.DataFrame:
    """多角形（GeoDataFrame、EPSG:6668）ごとに、面積と、駅800m・バス停300m・どちらかの範囲に入る面積（m²）。

    stations・stops は、polys の範囲から NEAR_M 以内のものだけを使う（隣の都道府県のものも入る）。
    """
    _, shapely = _geo()
    lon0 = float(np.mean(polys.total_bounds[[0, 2]]))
    crs = local_crs(lon0)
    pm = polys.to_crs(crs).geometry.values
    sm = stations.to_crs(crs).geometry.values if len(stations) else np.array([], dtype=object)
    bm = stops.to_crs(crs).geometry.values if len(stops) else np.array([], dtype=object)
    ext = shapely.buffer(shapely.box(*shapely.total_bounds(pm)), NEAR_M)
    sm = sm[shapely.intersects(sm, ext)] if len(sm) else sm
    bm = bm[shapely.intersects(bm, ext)] if len(bm) else bm
    rail = zone_parts(np.asarray(sm, dtype=object), RAIL_M)
    bus = zone_parts(np.asarray(bm, dtype=object), BUS_M)
    both_src = np.concatenate([shapely.buffer(sm, RAIL_M, quad_segs=32) if len(sm) else np.array([], dtype=object),
                               shapely.buffer(bm, BUS_M, quad_segs=32) if len(bm) else np.array([], dtype=object)])
    either = zone_parts(np.asarray(both_src, dtype=object), 0)
    pm = np.asarray(pm, dtype=object)
    return pd.DataFrame({"area": shapely.area(pm), "area_rail": covered_area(pm, rail),
                         "area_bus": covered_area(pm, bus), "area_any": covered_area(pm, either)}, index=polys.index)


# ---- 基本単位区から令和7年の町丁字へ（chiiki-od transit-coverage） ---------------------------------------------

KB_BOUNDARY = "census_r2_basic_unit_boundary"
OUTPUT = "transit_coverage"
SHARES = {"any": "駅800m・バス停300mのどちらか", "rail": "駅800m", "bus": "バス停300m"}
NOTES = [
    "駅：国土数値情報 鉄道データ（2025年度版、鋼索鉄道を除く）の駅から800m。バス停：国土数値情報 バス停留所（2022年度版）から300m。直線距離で、運行本数は考えない",
    "範囲に住む人口：令和2年国勢調査の基本単位区で、町丁字の中で範囲に住む人の割合を出し、令和7年国勢調査の町丁字の人口（総数・65歳以上）に掛けた。65歳以上も総数と同じ割合とみなす",
]


def load_basic_units(pref: str):
    """令和2年の基本単位区（形と人口）。同じ KEY_CODE の地物（島など。人口はどれか1つに入る）は1つにまとめる。"""
    gpd, shapely = _geo()
    f = paths.PROCESSED / f"{KB_BOUNDARY}.parquet"
    if not f.exists():
        raise SystemExit(f"{f.relative_to(paths.ROOT)} がありません。先に chiiki-od fetch {KB_BOUNDARY} --from-dir <フォルダ> と convert を実行してください")
    b = pd.read_parquet(f, columns=["key_code", "pref_code", "city", "pop_2020", "geometry"], filters=[("pref_code", "==", pref)])
    b["code5"] = b["pref_code"] + b["city"]
    geom = shapely.from_wkb(b["geometry"].to_numpy())
    g = gpd.GeoDataFrame(b[["key_code", "code5", "pop_2020"]], geometry=geom, crs=CRS)
    dup = g["key_code"].duplicated(keep=False)
    if dup.any():
        d = g[dup].dissolve(by="key_code", aggfunc={"code5": "first", "pop_2020": "sum"}).reset_index()
        g = pd.concat([g[~dup], d], ignore_index=True)
    g["pop_2020"] = g["pop_2020"].astype("float")
    return g.reset_index(drop=True)


def prefecture_coverage(pref: str, stations, stops, r7: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """1つの都道府県の、令和7年の町丁字（地区）ごとの、駅・バス停の範囲に住む割合と人口。

    戻り値の行：地区（unit。町丁字の地図と同じ）と、市区町村ごとの「境界につながらない地区」の残り（basis が「市区町村」）。
    """
    from . import areas, small_area_map

    gpd, shapely = _geo()
    kb = load_basic_units(pref)
    cov = coverage(kb, stations, stops)
    kb = kb.join(cov)
    # 基本単位区 → 令和2年の町丁字（代表点が入る地物）→ 令和7年の地区
    g = small_area_map.load_boundaries([pref])
    unit, method, unmatched = small_area_map.match(g, r7)
    units = small_area_map.build_units(g, unit, method, r7)
    r2_unit = units[["code", "r2_key_codes"]].assign(r2=units["r2_key_codes"].str.split(";")).explode("r2").set_index("r2")["code"]
    pts = gpd.GeoDataFrame(geometry=kb.representative_point(), crs=CRS)
    j = gpd.sjoin(pts, g[["KEY_CODE", "geometry"]], predicate="within", how="left")
    j = j[~j.index.duplicated(keep="first")]
    kb["r2"] = j["KEY_CODE"].reindex(kb.index).to_numpy()
    kb["unit"] = kb["r2"].map(r2_unit)
    area = kb["area"].where(kb["area"] > 0)
    for k in SHARES:
        kb[f"pop_{k}"] = kb["pop_2020"] * (kb[f"area_{k}"] / area).fillna(0)
    # 地区ごとの割合（令和2年の人口の分布。人口が0なら面積）
    sums = kb.groupby("unit")[["pop_2020", "area", *[f"pop_{k}" for k in SHARES], *[f"area_{k}" for k in SHARES]]].sum()
    vals = units.set_index("code")[["municipality_code", "municipality_name", "area_name", "unit_level", "pop_total", "pop_65plus"]]
    vals = vals[vals["pop_total"].notna() & ~vals["unit_level"].isin(["令和7年の値なし", "秘匿"])]
    rows = vals.join(sums, how="left")
    by_pop = rows["pop_2020"] > 0
    for k in SHARES:
        rows[f"share_{k}"] = np.where(by_pop, rows[f"pop_{k}"] / rows["pop_2020"].where(by_pop),
                                      rows[f"area_{k}"] / rows["area"].where(rows["area"] > 0))
    rows["basis"] = np.where(by_pop, "基本単位区", np.where(rows["area"] > 0, "面積", "なし"))
    # 市区町村ごとの割合（境界につながらない地区に使う）
    kb["muni"] = kb["unit"].map(vals["municipality_code"])
    old, _ = areas.to_current(kb["code5"])
    kb["muni"] = kb["muni"].fillna(old)
    m = kb.groupby("muni")[["pop_2020", *[f"pop_{k}" for k in SHARES]]].sum()
    muni_share = pd.DataFrame({k: m[f"pop_{k}"] / m["pop_2020"].where(m["pop_2020"] > 0) for k in SHARES})
    tot = r7[r7["level"] == 1].set_index("municipality_code")[["municipality_name", "pop_total", "pop_65plus"]]
    # 区をまたいでまとめた地区（浜松市の区の再編など）は、地区の市区町村に人口が寄るので、
    # 地区の人口の合計が市区町村の人口をこえる市区町村では、地区の人口を同じ比で縮める（合計を国勢調査の人口にそろえる）
    rows[["pop_total", "pop_65plus"]] = rows[["pop_total", "pop_65plus"]].astype("float")
    on_map = rows.groupby("municipality_code")[["pop_total", "pop_65plus"]].sum()
    factor = (tot[["pop_total", "pop_65plus"]].astype("float").reindex(on_map.index) / on_map).clip(upper=1).fillna(1)
    scaled = factor[(factor < 1).any(axis=1)]
    for c in ("pop_total", "pop_65plus"):
        rows[c] = rows[c] * rows["municipality_code"].map(factor[c]).fillna(1)
    on_map = rows.groupby("municipality_code")[["pop_total", "pop_65plus"]].sum()
    rest = tot[["pop_total", "pop_65plus"]].astype("float").sub(on_map.reindex(tot.index).fillna(0)).clip(lower=0).round(6)
    rest = rest[(rest["pop_total"] > 0) | (rest["pop_65plus"] > 0)]
    extra = pd.DataFrame({"municipality_code": rest.index, "municipality_name": tot.loc[rest.index, "municipality_name"].to_numpy(),
                          "area_name": "（境界につながらない地区）", "unit_level": "残り", "basis": "市区町村",
                          "pop_total": rest["pop_total"].to_numpy(), "pop_65plus": rest["pop_65plus"].to_numpy()},
                         index=pd.Index("REST:" + rest.index, name="code"))
    for k in SHARES:
        extra[f"share_{k}"] = muni_share[k].reindex(rest.index).to_numpy()
    out = pd.concat([rows.reset_index(names="code"), extra.reset_index()], ignore_index=True)
    out.insert(0, "pref_code", pref)
    keep = ["pref_code", "municipality_code", "municipality_name", "code", "area_name", "unit_level", "basis",
            "pop_total", "pop_65plus", *[f"share_{k}" for k in SHARES], "pop_2020"]
    out = out[keep]
    report = {"basic_units": len(kb), "pop_2020": float(kb["pop_2020"].sum()),
              "basic_units_without_area": int(kb["unit"].isna().sum()),
              "pop_2020_without_area": float(kb.loc[kb["unit"].isna(), "pop_2020"].sum()),
              "pop_2025": float(tot["pop_total"].sum()),
              "pop_2025_by_basis": {k: float(v) for k, v in out.groupby("basis")["pop_total"].sum().items()},
              "share_any_2020": float(kb["pop_any"].sum() / kb["pop_2020"].sum()) if kb["pop_2020"].sum() else None,
              "unmatched_r7_areas": len(unmatched),
              "scaled_municipalities": {k: round(float(v), 5) for k, v in scaled["pop_total"].items()}}
    return out, report


def build(prefs: list[str] | None = None) -> Path:
    """47都道府県（または指定の都道府県）の地区ごとの割合を data/processed/transit_coverage.parquet に書く。"""
    import json

    from . import manifest, small_area_map
    from .convert import write_parquet

    prefs = [f"{int(p):02d}" for p in prefs] if prefs else [f"{i:02d}" for i in range(1, 48)]
    stations, stops = load_stations(), load_bus_stops()
    r7_all = small_area_map.read_r7(prefs)
    dest = paths.PROCESSED / f"{OUTPUT}.parquet"
    frames, reports = [], {}
    if dest.exists() and len(prefs) < 47:
        old = pd.read_parquet(dest)
        frames.append(old[~old["pref_code"].isin(prefs)])
        reports = json.loads(_meta(dest).get("reports", "{}"))
    for pref in prefs:
        r7 = r7_all[r7_all["pref_code"] == pref].reset_index(drop=True)
        out, rep = prefecture_coverage(pref, stations, stops, r7)
        frames.append(out)
        reports[pref] = rep
        share = (out["share_any"] * out["pop_total"]).sum() / out["pop_total"].sum()
        print(f"{pref} {r7['pref_name'].iat[0]}: 地区 {len(out):,}、駅・バス停の範囲に住む割合 {share * 100:.1f}％"
              f"（令和2年の基本単位区で {rep['share_any_2020'] * 100:.1f}％）", flush=True)
    df = pd.concat(frames, ignore_index=True).sort_values(["pref_code", "municipality_code", "code"]).reset_index(drop=True)
    inputs = {d: manifest.load(d).get("files", {}) for d in (RAIL, BUS, KB_BOUNDARY, small_area_map.BOUNDARY,
                                                              "census_r7_small_area_age")}
    write_parquet(df, dest, {"generated_at": manifest.now(), "tool": "chiiki-od transit-coverage",
                             "rail_m": RAIL_M, "bus_m": BUS_M, "reports": json.dumps(reports, ensure_ascii=False),
                             "inputs": {d: {k: v.get("sha256") for k, v in f.items()} for d, f in inputs.items()}})
    print(f"保存しました: {dest.relative_to(paths.ROOT)}（{len(df):,}行）")
    return dest


def _meta(path: Path) -> dict:
    import json

    import pyarrow.parquet as pq

    md = pq.read_schema(path).metadata or {}
    return json.loads(md.get(b"chiiki_od", b"{}"))
