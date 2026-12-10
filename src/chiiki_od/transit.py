"""駅・バス停の近くに住む人口（公共交通の徒歩圏）。

駅から800m、バス停から300m の円（直線距離）の中に住む人口を数える。運行本数は考えない（基準の版）。

- 駅：国土数値情報 鉄道データ（N02）の駅。駅はホームの位置を表す線で、その線から800m。鋼索鉄道（ケーブルカー）は除く
- バス停：国土数値情報 バス停留所（P11、2022年度）。デマンドバスと高速バスは入っていない（データの側で除かれている）
- 人の住む場所：令和2年国勢調査の基本単位区（街区・集落ほどの単位）と、国土数値情報の500mメッシュ別将来推計人口の
  2020年の人口（国勢調査の250mメッシュがもと）。2025年は令和7年国勢調査の町丁字の人口（総数・65歳以上）を、
  2040年はメッシュの2040年の人口（総数・65歳以上・75歳以上）を配る（chiiki-od transit-coverage）。

計算（都道府県ごと）
1. 駅・バス停の円を、都道府県の中心を通る横メルカトル図法（メートル）で作り、重なりを除いて1つの範囲にする
   （駅だけ、バス停だけ、どちらか、の3つ）。隣の都道府県の駅・バス停も、都道府県の範囲から1km以内なら入れる。
2. 基本単位区とメッシュの交わり（片）を作る。基本単位区の人口（令和2年）を面積で片に分け（基本単位区の中では人が均等に住む）、
   メッシュ × 市区町村ごとの合計を、メッシュの2020年の人口に合わせる（人の住まないメッシュにかかる片は0になる）。
   片ごとに範囲に入る面積の割合を掛けて「範囲に住む人口（令和2年）」とする。
3. 2025年：基本単位区を、代表点がある令和2年の町丁字（境界データ）に入れ、町丁字の地図と同じつなぎ方
   （chiiki_od.small_area_map.match）で令和7年の町丁字（地区）にまとめ、地区ごとの「範囲に住む割合」を令和7年の人口に掛ける。
   メッシュにかからない地区は基本単位区の人口だけ、令和2年の人口が0の地区は面積の割合を使う。境界につながらない令和7年の地区
   （市区町村の人口と地区の合計の差）には、その市区町村全体の割合を使う。
4. 2040年：メッシュ × 市区町村ごとの「範囲に住む割合」を、メッシュの2040年の人口に掛ける（mesh_parts）。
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


MESH_YEARS = tuple(range(2025, 2071, 5))
MESH_VALUES = {"PT00": "pop", "PTN": "own", "PTC": "pop65", "PTD": "pop75"}


def parse_mesh500_dataset(ds: dict) -> tuple[pd.DataFrame, dict]:
    """国土数値情報 500mメッシュ別将来推計人口（都道府県ごとの ZIP の中の GeoJSON）。

    残す列：mesh_id・shicode（境界をまたぐメッシュは「_」でつないだまま）・pop_2020（PTN_2020）・
    年ごとの pop_YYYY（PT00）・own_YYYY（PTN、秘匿なしの総数）・pop65_YYYY（PTC）・pop75_YYYY（PTD）・
    hitoku_YYYY（秘匿記号）・gassan_YYYY（合算先メッシュ）・pref_code（ファイルの都道府県）。形は WKB。
    都道府県の境をまたぐメッシュは、両方のファイルに入っていることがある（読むときに1つにする）。
    """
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
        need = ["MESH_ID", "SHICODE", "PTN_2020"] + [f"{c}_{y}" for y in MESH_YEARS for c in MESH_VALUES] \
            + [f"{c}{y}" for y in MESH_YEARS for c in ("HITOKU", "GASSAN")]
        missing = [c for c in need if c not in g.columns]
        if missing:
            raise ValueError(f"{fs['key']}: 列 {missing[:5]} がありません（メッシュ別将来推計人口の形が変わった可能性があります）")
        df = pd.DataFrame({"pref_code": fs["key"][1:], "mesh_id": g["MESH_ID"].astype("string"),
                           "shicode": g["SHICODE"].astype("string"), "pop_2020": pd.to_numeric(g["PTN_2020"]).astype("float64")})
        for y in MESH_YEARS:
            for c, name in MESH_VALUES.items():
                df[f"{name}_{y}"] = pd.to_numeric(g[f"{c}_{y}"]).astype("float64")
            df[f"hitoku_{y}"] = g[f"HITOKU{y}"].astype("string")
            df[f"gassan_{y}"] = g[f"GASSAN{y}"].astype("string")
        if df["mesh_id"].duplicated().any():
            raise ValueError(f"{fs['key']}: 同じ MESH_ID が {int(df['mesh_id'].duplicated().sum())} 件あります")
        bad = ~df["shicode"].str.fullmatch(r"\d{5}(_\d{5})*")
        if bad.any():
            raise ValueError(f"{fs['key']}: SHICODE の形が違う行があります（{df.loc[bad, 'shicode'].head(3).tolist()}）")
        df["geometry"] = shapely.to_wkb(g.geometry.values, output_dimension=2)
        report[fs["key"]] = {"rows": len(df), "pop_2020": round(float(df["pop_2020"].sum()), 1),
                             "pop_2040": round(float(df["pop_2040"].sum()), 1),
                             "multi_municipality": int(df["shicode"].str.contains("_").sum()),
                             "hitoku_2040": int((df["hitoku_2040"] == "*").sum())}
        frames.append(df)
    out = pd.concat(frames, ignore_index=True)
    print(f"  メッシュ {len(out):,}（2020年の人口 {out['pop_2020'].sum():,.0f}、2040年 {out['pop_2040'].sum():,.0f}）")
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


def zones(polys, stations, stops) -> tuple[str, dict[str, np.ndarray]]:
    """polys（GeoDataFrame、EPSG:6668）の範囲の、駅800m・バス停300m・どちらかの範囲（zone_parts）と、使った座標系。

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
    return crs, {"rail": rail, "bus": bus, "any": either}


def areas_in(pm: np.ndarray, parts: dict[str, np.ndarray], index=None) -> pd.DataFrame:
    """多角形（メートルの座標）ごとに、面積と、範囲（zones の parts）に入る面積（m²）。"""
    _, shapely = _geo()
    pm = np.asarray(pm, dtype=object)
    return pd.DataFrame({"area": shapely.area(pm), **{f"area_{k}": covered_area(pm, parts[k]) for k in ("rail", "bus", "any")}},
                        index=index)


def coverage(polys, stations, stops) -> pd.DataFrame:
    """多角形（GeoDataFrame、EPSG:6668）ごとに、面積と、駅800m・バス停300m・どちらかの範囲に入る面積（m²）。"""
    crs, parts = zones(polys, stations, stops)
    return areas_in(polys.to_crs(crs).geometry.values, parts, index=polys.index)


# ---- 基本単位区・メッシュから令和7年の町丁字と2040年へ（chiiki-od transit-coverage） ---------------------------

KB_BOUNDARY = "census_r2_basic_unit_boundary"
MESH = "ksj_mesh500_projection_r6"
OUTPUT = "transit_coverage"
OUTPUT_2040 = "transit_coverage_2040"
MESH_YEAR = 2040
SHARES = {"any": "駅800m・バス停300mのどちらか", "rail": "駅800m", "bus": "バス停300m"}
NOTES = [
    "駅：国土数値情報 鉄道データ（2025年度版、鋼索鉄道を除く）の駅から800m。バス停：国土数値情報 バス停留所（2022年度版）から300m。直線距離で、運行本数は考えない",
    "範囲に住む人口：令和2年国勢調査の基本単位区の人口を、国土数値情報 500mメッシュ別将来推計人口の2020年の人口（国勢調査の250mメッシュがもと）に合わせて、"
    "町丁字の中で範囲に住む人の割合を出し、令和7年国勢調査の町丁字の人口（総数・65歳以上）に掛けた。65歳以上も総数と同じ割合とみなす",
]
NOTES_2040 = [
    "2040年の人口：国土数値情報 500mメッシュ別将来推計人口（令和6年国政局推計。市区町村・男女・5歳階級の合計を社人研の令和5年推計に合わせたもの）",
    "メッシュの中で範囲に住む人の割合は、令和2年国勢調査の基本単位区の人口で出し（2040年もメッシュの中の人の分布は2020年と同じとみなす）、"
    "メッシュの2040年の人口（総数・65歳以上・75歳以上）に掛けた",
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


def load_mesh(pref: str):
    """1つの都道府県のファイルのメッシュ（形と、2020年・MESH_YEAR 年の人口）。"""
    gpd, shapely = _geo()
    f = paths.PROCESSED / f"{MESH}.parquet"
    if not f.exists():
        raise SystemExit(f"{f.relative_to(paths.ROOT)} がありません。先に chiiki-od fetch {MESH} --from-dir <フォルダ> と convert を実行してください")
    y = MESH_YEAR
    cols = ["pref_code", "mesh_id", "shicode", "pop_2020", f"pop_{y}", f"own_{y}", f"pop65_{y}", f"pop75_{y}",
            f"hitoku_{y}", f"gassan_{y}", "geometry"]
    m = pd.read_parquet(f, columns=cols, filters=[("pref_code", "==", pref)])
    for c in ("pref_code", "mesh_id", "shicode", f"hitoku_{y}", f"gassan_{y}"):
        m[c] = m[c].astype("string").fillna("").astype(object)
    return gpd.GeoDataFrame(m.drop(columns="geometry"), geometry=shapely.from_wkb(m["geometry"].to_numpy()), crs=CRS)


def mesh_parts(mesh: pd.DataFrame, by_muni: pd.DataFrame, by_cell: pd.DataFrame) -> pd.DataFrame:
    """メッシュの値を、メッシュの中の市区町村（SHICODE。境界をまたぐメッシュは複数）に分け、範囲に住む割合を付ける。

    - 分け方：メッシュの中の、その市区町村の基本単位区の令和2年の人口（片の合計）の比。人口がなければ片の面積の比、
      片もなければ等分。浜通り地域（07999）は13市町村のどれかに分ける
    - 範囲に住む割合：その市区町村の片の人口で出す（basis「基本単位区」）。片に人口がなければ、メッシュの中のすべての片の人口
      （「基本単位区（メッシュ全体）」）、それもなければメッシュの面積（「面積」）
    - 65歳以上・75歳以上：秘匿されたメッシュ（HITOKU「*」）の年齢別の人口は合算先（「@」）に入っているので、
      合算先の PTC・PTD ÷ PT00 の比を、合算先と秘匿のメッシュの総数（PTN）に掛ける
    """
    from .demand import HAMADORI, HAMADORI_CODE

    y = MESH_YEAR
    m = mesh.reset_index(drop=True)
    key = list(zip(m["pref_code"], m["mesh_id"], strict=True))
    grp = [(p, d) if h == "*" else (p, i) for p, i, h, d in zip(m["pref_code"], m["mesh_id"], m[f"hitoku_{y}"], m[f"gassan_{y}"], strict=True)]
    by_key = pd.DataFrame({"pop": m[f"pop_{y}"].to_numpy(), "pop65": m[f"pop65_{y}"].to_numpy(), "pop75": m[f"pop75_{y}"].to_numpy()},
                          index=pd.MultiIndex.from_tuples(key))
    g = by_key.reindex(pd.MultiIndex.from_tuples(grp))
    den = g["pop"].to_numpy()
    r65 = np.where(den > 0, g["pop65"].to_numpy() / np.where(den > 0, den, 1), 0.0)
    r75 = np.where(den > 0, g["pop75"].to_numpy() / np.where(den > 0, den, 1), 0.0)
    m["r65"], m["r75"] = r65, r75
    codes = m["shicode"].str.split("_").apply(
        lambda cs: sorted({x for c in cs for x in (HAMADORI if c == HAMADORI_CODE else [c])}))
    parts = m[["pref_code", "mesh_id", "pop_2020", f"own_{y}", "r65", "r75"]].assign(code5=codes).explode("code5")
    pk = pd.MultiIndex.from_arrays([parts["mesh_id"], parts["code5"]])
    pieces = by_muni.reindex(pk).fillna(0)
    for c in ["pop_2020", "area", *[f"pop_{k}" for k in SHARES]]:
        parts[f"pc_{c}"] = pieces[c].to_numpy()
    gsum = parts.groupby("mesh_id")[["pc_pop_2020", "pc_area"]].transform("sum")
    n = parts.groupby("mesh_id")["code5"].transform("size")
    w = np.where(gsum["pc_pop_2020"] > 0, parts["pc_pop_2020"] / gsum["pc_pop_2020"].where(gsum["pc_pop_2020"] > 0),
                 np.where(gsum["pc_area"] > 0, parts["pc_area"] / gsum["pc_area"].where(gsum["pc_area"] > 0), 1 / n))
    # メッシュ全体（すべての市区町村の片）と、メッシュの面積の割合
    cell = by_muni.groupby(level="mesh_id")[["pop_2020", *[f"pop_{k}" for k in SHARES]]].sum()
    cell = cell.reindex(parts["mesh_id"])
    area = by_cell.reindex(parts["mesh_id"])
    own = parts["pc_pop_2020"].to_numpy() > 0
    whole = ~own & (cell["pop_2020"].fillna(0).to_numpy() > 0)
    out = pd.DataFrame({"pref_code": parts["pref_code"].to_numpy(), "mesh_id": parts["mesh_id"].to_numpy(),
                        "code5": parts["code5"].to_numpy(),
                        "basis": np.where(own, "基本単位区", np.where(whole, "基本単位区（メッシュ全体）", "面積"))})
    for k in SHARES:
        s_own = parts[f"pc_pop_{k}"].to_numpy() / np.where(own, parts["pc_pop_2020"].to_numpy(), 1)
        s_cell = cell[f"pop_{k}"].to_numpy() / np.where(whole, cell["pop_2020"].to_numpy(), 1)
        s_area = area[f"area_{k}"].to_numpy() / np.where(area["area"].to_numpy() > 0, area["area"].to_numpy(), 1)
        out[f"share_{k}"] = np.clip(np.where(own, s_own, np.where(whole, s_cell, s_area)), 0, 1)
    out["weight"] = w
    out["pop_2020"] = parts["pop_2020"].to_numpy() * w
    out[f"pop_{y}"] = parts[f"own_{y}"].to_numpy() * w
    out[f"pop65_{y}"] = out[f"pop_{y}"] * parts["r65"].to_numpy()
    out[f"pop75_{y}"] = out[f"pop_{y}"] * parts["r75"].to_numpy()
    return out


def mesh_pieces(kb, cells, crs: str, parts: dict[str, np.ndarray]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """基本単位区とメッシュの交わり（片）ごとの、令和2年の人口と、駅・バス停の範囲に住む人口（令和2年）。

    kb：基本単位区（load_basic_units）、cells：メッシュの形（列 mesh_id、EPSG:6668）、crs・parts：zones の戻り値。
    片に、基本単位区の人口を面積で分け（基本単位区の中では人が均等に住むとみなす）、片ごとに範囲に入る面積の割合を掛ける。
    市区町村は基本単位区のもの（令和2年のコード）。

    戻り値：片の表（列 kb（kb の行番号）・mesh_id・code5・pop_2020・area・pop_*・area_*）と、
    メッシュごとの面積と範囲に入る面積（基本単位区のない所の代わりに使う）。
    """
    _, shapely = _geo()
    km = np.asarray(kb.to_crs(crs).geometry.values, dtype=object)
    cm = np.asarray(cells.to_crs(crs).geometry.values, dtype=object)
    ki, ci = shapely.STRtree(cm).query(km, predicate="intersects")
    inter = shapely.intersection(km[ki], cm[ci])
    a = shapely.area(inter)
    ok = a > 0
    ki, ci, inter, a = ki[ok], ci[ok], inter[ok], a[ok]
    kb_area = shapely.area(km)
    cov = areas_in(inter, parts)
    pieces = pd.DataFrame({"kb": ki, "mesh_id": cells["mesh_id"].to_numpy()[ci], "code5": kb["code5"].to_numpy()[ki],
                           "pop_2020": kb["pop_2020"].to_numpy()[ki] * a / kb_area[ki], "area": a})
    for k in SHARES:
        frac = (cov[f"area_{k}"].to_numpy() / a).clip(0, 1)
        pieces[f"pop_{k}"] = pieces["pop_2020"] * frac
        pieces[f"area_{k}"] = cov[f"area_{k}"].to_numpy()
    by_cell = areas_in(cm, parts, index=pd.Index(cells["mesh_id"].to_numpy(), name="mesh_id"))
    return pieces, by_cell


def by_mesh_muni(pieces: pd.DataFrame) -> pd.DataFrame:
    """片を、メッシュ × 市区町村ごとに足す。"""
    return pieces.drop(columns="kb").groupby(["mesh_id", "code5"]).sum()


def fit_pieces(pieces: pd.DataFrame, parts: pd.DataFrame) -> pd.DataFrame:
    """片の人口（と範囲に住む人口）を、メッシュ × 市区町村ごとの合計がメッシュの2020年の人口（mesh_parts の pop_2020）になるよう
    同じ比で増減する。メッシュの行のない片（人の住まないメッシュ、そのメッシュが割り当てられていない市区町村）は0になる。"""
    sums = pieces.groupby(["mesh_id", "code5"])["pop_2020"].sum()
    target = parts.groupby(["mesh_id", "code5"])["pop_2020"].sum().reindex(sums.index).fillna(0)
    scale = (target / sums.where(sums > 0)).fillna(0)
    f = scale.reindex(pd.MultiIndex.from_arrays([pieces["mesh_id"], pieces["code5"]])).fillna(0).to_numpy()
    out = pieces[["kb"]].copy()
    for c in ("pop_2020", *[f"pop_{k}" for k in SHARES]):
        out[c] = pieces[c].to_numpy() * f
    return out


def prefecture_coverage(pref: str, stations, stops, r7: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """1つの都道府県の、令和7年の町丁字（地区）ごとの割合と人口（2025年）と、メッシュ × 市区町村ごとの割合と人口（2040年）。

    2025年の行：地区（unit。町丁字の地図と同じ）と、市区町村ごとの「境界につながらない地区」の残り（basis が「市区町村」）。
    """
    from . import areas, small_area_map

    gpd, shapely = _geo()
    kb = load_basic_units(pref)
    mesh = load_mesh(pref)
    ext = gpd.GeoDataFrame(geometry=np.concatenate([np.asarray(kb.geometry.values, dtype=object),
                                                    np.asarray(mesh.geometry.values, dtype=object)]), crs=CRS)
    crs, zparts = zones(ext, stations, stops)
    kb = kb.join(areas_in(kb.to_crs(crs).geometry.values, zparts, index=kb.index))
    pieces, by_cell = mesh_pieces(kb, mesh[["mesh_id", "geometry"]], crs, zparts)
    parts = mesh_parts(mesh, by_mesh_muni(pieces), by_cell)
    fitted = fit_pieces(pieces, parts).groupby("kb").sum().reindex(kb.index).fillna(0)
    for c in ("pop_2020", *[f"pop_{k}" for k in SHARES]):
        kb[f"fit_{c}"] = fitted[c].to_numpy()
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
    # 地区ごとの割合（メッシュに合わせた人口の分布。メッシュにかからなければ基本単位区の人口、人口が0なら面積）
    fit_cols = [f"fit_pop_{k}" for k in ("2020", *SHARES)]
    sums = kb.groupby("unit")[["pop_2020", "area", *fit_cols, *[f"pop_{k}" for k in SHARES], *[f"area_{k}" for k in SHARES]]].sum()
    vals = units.set_index("code")[["municipality_code", "municipality_name", "area_name", "unit_level", "pop_total", "pop_65plus"]]
    vals = vals[vals["pop_total"].notna() & ~vals["unit_level"].isin(["令和7年の値なし", "秘匿"])]
    rows = vals.join(sums, how="left")
    by_fit = rows["fit_pop_2020"] > 0
    by_pop = ~by_fit & (rows["pop_2020"] > 0)
    for k in SHARES:
        rows[f"share_{k}"] = np.where(by_fit, rows[f"fit_pop_{k}"] / rows["fit_pop_2020"].where(by_fit),
                                      np.where(by_pop, rows[f"pop_{k}"] / rows["pop_2020"].where(by_pop),
                                               rows[f"area_{k}"] / rows["area"].where(rows["area"] > 0)))
    rows["basis"] = np.where(by_fit, "基本単位区", np.where(by_pop, "基本単位区（メッシュなし）",
                                                        np.where(rows["area"] > 0, "面積", "なし")))
    # 市区町村ごとの割合（境界につながらない地区に使う）
    kb["muni"] = kb["unit"].map(vals["municipality_code"])
    old, _ = areas.to_current(kb["code5"])
    kb["muni"] = kb["muni"].fillna(old)
    m = kb.groupby("muni")[fit_cols].sum()
    muni_share = pd.DataFrame({k: m[f"fit_pop_{k}"] / m["fit_pop_2020"].where(m["fit_pop_2020"] > 0) for k in SHARES})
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
    y = MESH_YEAR
    p40 = parts[f"pop_{y}"]
    report = {"basic_units": len(kb), "pop_2020": float(kb["pop_2020"].sum()),
              "basic_units_without_area": int(kb["unit"].isna().sum()),
              "pop_2020_without_area": float(kb.loc[kb["unit"].isna(), "pop_2020"].sum()),
              "pop_2025": float(tot["pop_total"].sum()),
              "pop_2025_by_basis": {k: float(v) for k, v in out.groupby("basis")["pop_total"].sum().items()},
              "share_any_2020": float(kb["fit_pop_any"].sum() / kb["fit_pop_2020"].sum()) if kb["fit_pop_2020"].sum() else None,
              "share_any_2020_basic_units_only": float(kb["pop_any"].sum() / kb["pop_2020"].sum()) if kb["pop_2020"].sum() else None,
              "mesh_pop_2020": float(mesh["pop_2020"].sum()), "fitted_pop_2020": float(kb["fit_pop_2020"].sum()),
              "unmatched_r7_areas": len(unmatched),
              "scaled_municipalities": {k: round(float(v), 5) for k, v in scaled["pop_total"].items()},
              "meshes": len(mesh), "mesh_parts": len(parts), f"pop_{y}": float(p40.sum()),
              f"share_any_{y}": float((parts["share_any"] * p40).sum() / p40.sum()) if p40.sum() else None,
              f"pop_{y}_by_basis": {k: float(v) for k, v in p40.groupby(parts["basis"]).sum().items()},
              "multi_municipality_meshes": int(mesh["shicode"].str.contains("_").sum())}
    return out, parts, report


def build(prefs: list[str] | None = None) -> tuple[Path, Path]:
    """47都道府県（または指定の都道府県）について、令和7年の地区ごとの割合（data/processed/transit_coverage.parquet）と、
    メッシュ × 市区町村ごとの2040年の人口と割合（data/processed/transit_coverage_2040.parquet）を書く。"""
    import json

    from . import manifest, small_area_map
    from .convert import write_parquet

    y = MESH_YEAR
    prefs = [f"{int(p):02d}" for p in prefs] if prefs else [f"{i:02d}" for i in range(1, 48)]
    stations, stops = load_stations(), load_bus_stops()
    r7_all = small_area_map.read_r7(prefs)
    dest, dest40 = paths.PROCESSED / f"{OUTPUT}.parquet", paths.PROCESSED / f"{OUTPUT_2040}.parquet"
    frames, frames40, reports = [], [], {}
    if dest.exists() and dest40.exists() and len(prefs) < 47:
        old, old40 = pd.read_parquet(dest), pd.read_parquet(dest40)
        frames.append(old[~old["pref_code"].isin(prefs)])
        frames40.append(old40[~old40["pref_code"].isin(prefs)])
        reports = json.loads(_meta(dest).get("reports", "{}"))
    for pref in prefs:
        r7 = r7_all[r7_all["pref_code"] == pref].reset_index(drop=True)
        out, parts, rep = prefecture_coverage(pref, stations, stops, r7)
        frames.append(out)
        frames40.append(parts)
        reports[pref] = rep
        share = (out["share_any"] * out["pop_total"]).sum() / out["pop_total"].sum()
        print(f"{pref} {r7['pref_name'].iat[0]}: 地区 {len(out):,}、駅・バス停の範囲に住む割合 2025年 {share * 100:.1f}％"
              f"（2020年 {rep['share_any_2020'] * 100:.1f}％、基本単位区だけなら {rep['share_any_2020_basic_units_only'] * 100:.1f}％）、"
              f"{y}年 {(rep[f'share_any_{y}'] or 0) * 100:.1f}％", flush=True)
    df = pd.concat(frames, ignore_index=True).sort_values(["pref_code", "municipality_code", "code"]).reset_index(drop=True)
    df40 = pd.concat(frames40, ignore_index=True).sort_values(["pref_code", "code5", "mesh_id"]).reset_index(drop=True)
    inputs = {d: manifest.load(d).get("files", {}) for d in (RAIL, BUS, KB_BOUNDARY, MESH, small_area_map.BOUNDARY,
                                                              "census_r7_small_area_age")}
    meta = {"generated_at": manifest.now(), "tool": "chiiki-od transit-coverage", "rail_m": RAIL_M, "bus_m": BUS_M,
            "reports": json.dumps(reports, ensure_ascii=False),
            "inputs": {d: {k: v.get("sha256") for k, v in f.items()} for d, f in inputs.items()}}
    write_parquet(df, dest, meta)
    write_parquet(df40, dest40, {**meta, "year": y})
    print(f"保存しました: {dest.relative_to(paths.ROOT)}（{len(df):,}行）・{dest40.relative_to(paths.ROOT)}（{len(df40):,}行）")
    return dest, dest40


def _meta(path: Path) -> dict:
    import json

    import pyarrow.parquet as pq

    md = pq.read_schema(path).metadata or {}
    return json.loads(md.get(b"chiiki_od", b"{}"))


