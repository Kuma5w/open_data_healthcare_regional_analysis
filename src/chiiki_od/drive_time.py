"""いちばん近い急性期の病院までの、自動車での時間（到達圏）。

「いちばん近い病院までの時間」だけを、病院の側から1回の探索でまとめて求める。出発地と病院のすべての組の時間は計算しない。

- 道路：国土数値情報 道路データ（N13、2024年9月）。線の端点の座標が一致するところをつないで道路網にする。
  一方通行・右左折の制限・信号は考えない（どちら向きにも同じ時間で通れるとみなす）。有料道路も使う
- 速さ：令和3年度 全国道路・街路交通情勢調査の、昼間（非混雑時）の旅行速度。市区町村 × 道路の種類 × 人口集中地区に当たるかどうか
  （reference/road_speed_r3_area.csv・motorway_km_r3.csv。足りないところは都道府県の値、reference/road_speed_r3.csv）。
  信号待ちなどの影響は、平均として入っている
- 病院：病床機能報告（令和6年度の実績）による急性期病院A・B基準（実績）の目安（chiiki_od.acute_care、
  site/results/ambulance_per_100k.facility.csv の acute_ab）。位置は reference/acute_hospital_locations.csv
- 人口：国土数値情報 500mメッシュ別将来推計人口の2025年と2040年

計算（chiiki-od drive-time → data/processed/drive_time.parquet）
1. 道路の線ごとに「長さ ÷ 速さ」を時間（分）とし、端点を節点、線を辺とする網を作る。
2. 病院を、いちばん近い道路の節点（高速道路を除く幅3m以上の道で、つながった道の長さが5km以上のもの）に置く。
3. すべての病院から同時に最短経路を探す（scipy.sparse.csgraph.dijkstra の min_only=True）。
   節点ごとに、最初に届いた時間がいちばん近い病院までの時間になる。県境も区域の境もこえて探す。
4. 500mメッシュごとに、メッシュの中の道路の節点のうち、時間内に届く節点の割合を出す。
5. メッシュの人口にその割合を掛けて、市区町村ごとに足す。市区町村ごとの人口の合計は、2025年は令和7年国勢調査、
   2040年は社人研の推計に合わせる（割合は変えない）。
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from . import areas, paths, transit

ROADS = "ksj_roads_n13_2024"
HIGHWAYS = "ksj_highways_n06_2024"
HOSPITALS = "iryo_joho_hospital"
MESH = transit.MESH
OUTPUT = "drive_time"
SPEED_TABLE = "road_speed_r3.csv"
AREA_SPEED_TABLE = "road_speed_r3_area.csv"
MOTORWAY_SPEED_TABLE = "motorway_km_r3.csv"
MOTORWAY_TABLE = "motorway_links_n13_2024.csv"
LOCATION_TABLE = "acute_hospital_locations.csv"
FACILITY_RESULT = "ambulance_per_100k.facility.csv"

YEARS = (2025, 2040)
LIMITS = (30, 60)
VARIANTS = {"": 1.0, "_slow": 1.1, "_fast": 0.9}  # 所要時間が1割長い・短いときの割合も出す（速さの仮定の影響を見るため）
POPS = [f"{c}_{y}" for y in YEARS for c in ("pop", "pop65", "pop75")]
TARGETS = {"a": "急性期病院Aの目安", "ab": "急性期病院A・Bの目安"}

SCALE = 10_000_000  # 座標の整数の単位（1e-7 度）
MIN_COMPONENT_KM = 5.0  # 病院・住む人を載せる道は、つながった道の長さがこれ以上のもの
MESH_SNAP_KM = 1.0  # メッシュの中に道の節点がないとき、メッシュの中心からこの距離の内側の節点を使う
EXPRESSWAY_NEAR_M = 25.0  # 高速道路データ（N06）の線からこの距離の内側で、向きがほぼ同じ国道は自動車専用道路とみなす
EXPRESSWAY_ANGLE = 20.0
HIGHWAY_NEAR_M = 150.0  # 道路分類「高速自動車国道等」の線に、高速道路データの種別を当てる距離
NARROW_KMH = 10.0  # 幅3m未満の道の仮の速さ
MAX_ORDINARY_KMH = 60.0  # 一般道の速さの上限（法定の最高速度）
MIN_SPEED_KM = 3.0  # 市区町村の速さは、調べた道の長さがこれ以上のときに使う（なければ都道府県、全国の値）
BUILT_UP_POP = 1000  # 500mメッシュの人口がこれ以上（1km2あたり4,000人ほど）なら、人口集中地区に当たるところとみなす
MIDDLE_WIDTH_RATIO = 0.82  # 幅3〜5.5m の市区町村道などの速さの、幅5.5m以上の道に対する比（同じ調査の一般都道府県道の比）
MAX_MINUTES = 240.0  # これより遠いところは探さない

NOTE_METHOD = (
    "「いちばん近い病院までの時間」だけを、病院の側から1回の探索でまとめて求めています。"
    "出発地と病院のすべての組の時間は計算していないので、2番目に近い病院までの時間や、時間内に行ける病院の数は分かりません"
)
NOTES = [
    NOTE_METHOD,
    "道路：国土数値情報 道路データ（2024年9月）。速さ：令和3年度 全国道路・街路交通情勢調査の昼間（非混雑時）の旅行速度（市区町村 × 道路の種類）。"
    "有料道路も使う。一方通行・右左折の制限・渋滞・フェリーは考えない",
    "人口：国土数値情報 500mメッシュ別将来推計人口（令和6年国政局推計）の2025年と2040年の値で地域の中の分布を取り、"
    "市区町村ごとの合計を、2025年は令和7年国勢調査、2040年は社人研の推計（令和5年推計）に合わせた",
]


# ---- 取り込み（chiiki-od convert） --------------------------------------------------------------------------

def _km_per_degree(lat: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """緯度 lat（度）での、経度1度・緯度1度の長さ（km、GRS80 の近似式）。"""
    p = np.radians(lat)
    return 111.412 * np.cos(p) - 0.0935 * np.cos(3 * p), 111.132 - 0.5594 * np.cos(2 * p)


def line_table(geoms: np.ndarray) -> pd.DataFrame:
    """線（LineString の配列、緯度経度）ごとの、端点・まん中の線分の中点と向き・長さ。"""
    import shapely

    xy, idx = shapely.get_coordinates(geoms, return_index=True)
    n = len(geoms)
    count = np.bincount(idx, minlength=n)
    if (count < 2).any():
        raise ValueError("点が2つ未満の線があります")
    start = np.r_[0, np.cumsum(count)[:-1]]
    end = start + count - 1
    kx, ky = _km_per_degree(xy[:, 1])
    dx = np.diff(xy[:, 0]) * (kx[1:] + kx[:-1]) / 2
    dy = np.diff(xy[:, 1]) * (ky[1:] + ky[:-1]) / 2
    same = idx[1:] == idx[:-1]
    km = np.bincount(idx[1:][same], weights=np.hypot(dx, dy)[same], minlength=n)
    half = start + (count - 1) // 2  # まん中の線分の始まりの点
    half = np.minimum(half, end - 1)
    q = np.rint(xy * SCALE).astype(np.int64)
    az = np.degrees(np.arctan2(dy[half], dx[half])) % 180
    return pd.DataFrame({
        "x1": q[start, 0].astype("int32"), "y1": q[start, 1].astype("int32"),
        "x2": q[end, 0].astype("int32"), "y2": q[end, 1].astype("int32"),
        "xm": ((q[half, 0] + q[half + 1, 0]) // 2).astype("int32"), "ym": ((q[half, 1] + q[half + 1, 1]) // 2).astype("int32"),
        "azimuth": np.floor(az).astype("int16"), "km": km.astype("float32"),
    })


def parse_roads_dataset(ds: dict) -> tuple[pd.DataFrame, dict]:
    """国土数値情報 道路データ（N13、1次メッシュごとの Shapefile の ZIP）。通常部で、建設中でない線だけを残す。"""
    import pyogrio

    from .fetch import raw_path

    cols = ["N13_002", "N13_003", "N13_004", "N13_006", "N13_007"]
    frames, report = [], {}
    for fs in ds["files"]:
        src = raw_path(ds["id"], fs)
        with zipfile.ZipFile(src) as zf:
            shp = [n for n in zf.namelist() if n.lower().endswith(".shp")]
        if len(shp) != 1:
            raise ValueError(f"{fs['key']}: ZIP の中に Shapefile が {len(shp)} 個あります")
        g = pyogrio.read_dataframe(f"/vsizip/{src}/{shp[0]}", columns=cols)
        transit._check_crs(g, fs["key"])
        if missing := [c for c in cols if c not in g.columns]:
            raise ValueError(f"{fs['key']}: 列 {missing} がありません（道路データの形が変わった可能性があります）")
        if set(g.geom_type.unique()) - {"LineString"}:
            raise ValueError(f"{fs['key']}: 線でない形があります（{sorted(g.geom_type.unique())}）")
        k = g[(g["N13_002"] == "1") & (g["N13_004"] != "5")]
        report[fs["key"]] = {"rows": len(g), "kept": len(k)}
        if not len(k):  # 車の通れる道のない島など
            continue
        df = line_table(k.geometry.to_numpy())
        for c, name in (("N13_003", "road_class"), ("N13_006", "width"), ("N13_007", "toll")):
            df[name] = pd.to_numeric(k[c].to_numpy()).astype("int8")
        frames.append(df)
        report[fs["key"]]["km"] = round(float(df["km"].sum()), 1)
        print(f"  {fs['key']}: {len(g):,} 線（使うもの {len(df):,}）", flush=True)
    out = pd.concat(frames, ignore_index=True)
    print(f"  道路 {len(out):,} 線、{out['km'].sum():,.0f} km")
    return out, report


def parse_highways_dataset(ds: dict) -> tuple[pd.DataFrame, dict]:
    """国土数値情報 高速道路時系列データ（N06）の区間のうち、いまも続いているもの（設置期間の終了年が9999）。"""
    from .fetch import raw_path

    gpd, shapely = transit._geo()
    (fs,) = ds["files"]
    g = gpd.read_file(raw_path(ds["id"], fs))
    transit._check_crs(g, fs["key"])
    now = g[g["N06_003"].astype("Int64") == 9999]
    df = pd.DataFrame({"name": now["N06_007"].astype("string"), "category": pd.to_numeric(now["N06_008"]).astype("int64"),
                       "lanes": pd.to_numeric(now["N06_010"]).astype("int64")}).reset_index(drop=True)
    df["geometry"] = shapely.to_wkb(now.geometry.to_numpy(), output_dimension=2)
    report = {fs["key"]: {"rows": len(g), "current": len(df), "category": {int(k): int(v) for k, v in df["category"].value_counts().sort_index().items()}}}
    print(f"  高速道路の区間 {len(df):,}（種別 {report[fs['key']]['category']}）")
    return df, report


def parse_hospital_dataset(ds: dict) -> tuple[pd.DataFrame, dict]:
    """医療情報ネットのオープンデータ 病院（施設票）。時点ごとの ZIP の中の CSV を、1つの表にする。"""
    from .fetch import raw_path

    frames, report = [], {}
    for fs in ds["files"]:
        with zipfile.ZipFile(raw_path(ds["id"], fs)) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if len(names) != 1:
                raise ValueError(f"{fs['key']}: ZIP の中に CSV が {len(names)} 個あります")
            d = pd.read_csv(io.BytesIO(zf.read(names[0])), dtype=str, encoding="utf-8-sig", keep_default_na=False)
        df = pd.DataFrame({
            "source": fs["key"], "iryo_id": d["ID"], "name": d["正式名称"].str.strip(),
            "code5": d["都道府県コード"].str.zfill(2) + d["市区町村コード"].str.zfill(3),
            "address": d["所在地"].str.strip(), "lat": pd.to_numeric(d["所在地座標（緯度）"], errors="coerce"),
            "lon": pd.to_numeric(d["所在地座標（経度）"], errors="coerce")})
        report[fs["key"]] = {"rows": len(df), "no_location": int(df["lat"].isna().sum())}
        frames.append(df)
    out = pd.concat(frames, ignore_index=True)
    counts = "、".join(f"{k} {v['rows']:,}" for k, v in report.items())
    print(f"  病院 {counts}")
    return out, report


# ---- メッシュの番号 -----------------------------------------------------------------------------------------

def mesh500_code(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """2分の1地域メッシュ（500m）の番号（9桁の整数）。"""
    la, lo = np.asarray(lat, dtype=float) * 120, (np.asarray(lon, dtype=float) - 100) * 80  # 3次メッシュ（30秒・45秒）の数
    la, lo = la + 1e-9, lo + 1e-9
    i, j = np.floor(la).astype(np.int64), np.floor(lo).astype(np.int64)
    p, u = i // 80, j // 80
    q, v = (i % 80) // 10, (j % 80) // 10
    r, w = (i % 80) % 10, (j % 80) % 10
    half = 1 + 2 * (la - i >= 0.5) + (lo - j >= 0.5)
    code = p * 100 + u
    code = code * 100 + q * 10 + v
    code = code * 100 + r * 10 + w
    return code * 10 + half.astype(np.int64)


def mesh500_center(code: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """2分の1地域メッシュの中心の経度・緯度。"""
    c = np.asarray(code, dtype=np.int64)
    half = c % 10
    c3 = c // 10
    w, r = c3 % 10, c3 // 10 % 10
    v, q = c3 // 100 % 10, c3 // 1000 % 10
    u, p = c3 // 10_000 % 100, c3 // 1_000_000
    lat = (p * 80 + q * 10 + r + ((half - 1) // 2) * 0.5 + 0.25) / 120
    lon = 100 + (u * 80 + v * 10 + w + ((half - 1) % 2) * 0.5 + 0.25) / 80
    return lon, lat


def _xyz(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """緯度経度を、地球の中心からの直交座標（km）にする（近い点を探すため）。"""
    a, b = np.radians(np.asarray(lon, dtype=float)), np.radians(np.asarray(lat, dtype=float))
    return 6371.0 * np.column_stack([np.cos(b) * np.cos(a), np.cos(b) * np.sin(a), np.sin(b)])


# ---- 速さ ---------------------------------------------------------------------------------------------------

SPEED_KINDS = ("expressway", "motorway", "urban_expressway", "expressway_all", "national", "prefectural", "municipal")


def load_speeds() -> pd.DataFrame:
    """都道府県（行、コード2桁）× 道路の種類（列）の速さ（km/h）。値のないところは全国の値で埋める。"""
    s = pd.read_csv(paths.REFERENCE / SPEED_TABLE, dtype={"pref_code": str}).set_index("pref_code")[list(SPEED_KINDS)]
    return s.fillna(s.loc["00"])


AREA_KINDS = ("national", "prefectural", "municipal")  # 市区町村ごとの表（AREA_SPEED_TABLE）の道路の種類


def area_speeds(codes: np.ndarray) -> np.ndarray:
    """市区町村（コードの整数の配列）× AREA_KINDS × 人口集中地区の外・内（0・1）の速さ（km/h）。

    令和3年度 全国道路・街路交通情勢調査の区間ごとの、長さの合計 ÷ 所要時間の合計。調べた道の長さが MIN_SPEED_KM より短いときは、
    都道府県、それもなければ全国の値。市区町村道は政令指定都市しか調べていないので、どこも全国の値。MAX_ORDINARY_KMH をこえない。
    """
    t = pd.read_csv(paths.REFERENCE / AREA_SPEED_TABLE, dtype={"municipality_code": str})
    t["code"], _ = areas.to_current(t["municipality_code"])
    t["pref"] = t["code"].str[:2].astype(int)
    t["code"] = t["code"].astype(int)
    val = ["km", "minutes"]
    by_code = t.groupby(["code", "road", "built_up"])[val].sum()
    by_pref = t.groupby(["pref", "road", "built_up"])[val].sum()
    by_all = t.groupby(["road", "built_up"])[val].sum()
    out = np.full((len(codes), len(AREA_KINDS), 2), np.nan)
    for k, road in enumerate(AREA_KINDS):
        for b in (0, 1):
            whole = by_all.loc[(road, b)]
            out[:, k, b] = whole["km"] / whole["minutes"] * 60
            if road == "municipal":
                continue
            for table, key in ((by_pref, codes // 1000), (by_code, codes)):
                v = table.xs((road, b), level=("road", "built_up"))
                v = (v["km"] / v["minutes"] * 60)[v["km"] >= MIN_SPEED_KM].reindex(key).to_numpy()
                out[:, k, b] = np.where(np.isfinite(v), v, out[:, k, b])
    return np.minimum(out, MAX_ORDINARY_KMH)


def motorway_speeds(codes: np.ndarray) -> np.ndarray:
    """市区町村（コードの整数の配列）× 高速自動車国道・ほかの自動車専用道路・都市高速道路（SPEED_KINDS の0〜2）の速さ（km/h）。

    同じ調査の、自動車専用道路の区間の長さの合計 ÷ 所要時間の合計。長さが MIN_SPEED_KM より短いときは NaN。
    """
    t = pd.read_csv(paths.REFERENCE / MOTORWAY_SPEED_TABLE, dtype={"municipality_code": str, "road_type": str}).dropna(subset="kmh")
    code, _ = areas.to_current(t["municipality_code"])
    t = pd.DataFrame({"code": code.astype(int), "kind": t["road_type"].map({"1": 0, "2": 2}).fillna(1).astype(int), "km": t["km"], "hours": t["km"] / t["kmh"]})
    g = t[t["km"] > 0].groupby(["kind", "code"]).sum()
    out = np.full((len(codes), 3), np.nan)
    for k in range(3):
        v = g.loc[k]
        out[:, k] = (v["km"] / v["hours"])[v["km"] >= MIN_SPEED_KM].reindex(codes).to_numpy()
    return out


def link_kmh(kind: np.ndarray, width: np.ndarray, municipality: np.ndarray, built_up: np.ndarray) -> np.ndarray:
    """線ごとの速さ（km/h）。municipality は市区町村コードの整数、built_up は人口集中地区に当たるかどうか。"""
    codes, inv = np.unique(municipality, return_inverse=True)
    sp = load_speeds()
    lut = np.repeat(sp.to_numpy(dtype=float)[pd.Index(sp.index.astype(int)).get_indexer(codes // 1000)][:, :, None], 2, axis=2)
    lut[:, 4:7, :] = area_speeds(codes)
    fast = motorway_speeds(codes)[:, :, None]
    lut[:, :3, :] = np.where(np.isfinite(fast), fast, lut[:, :3, :])
    kmh = lut[inv, np.maximum(kind, 0), built_up.astype("int8")]
    kmh[(kind == 6) & (width == 2)] *= MIDDLE_WIDTH_RATIO
    kmh[kind < 0] = NARROW_KMH
    return kmh


def built_up_links(roads: pd.DataFrame, mesh_code: np.ndarray, mesh_pop: np.ndarray) -> np.ndarray:
    """線のまん中の500mメッシュの人口が BUILT_UP_POP 以上かどうか。"""
    dense = np.unique(mesh_code[mesh_pop >= BUILT_UP_POP])
    out = np.zeros(len(roads), dtype=bool)
    x, y = roads["xm"].to_numpy(), roads["ym"].to_numpy()
    for i in range(0, len(out), 2_000_000):
        s = slice(i, i + 2_000_000)
        out[s] = np.isin(mesh500_code(x[s] / SCALE, y[s] / SCALE), dense)
    return out


def _polylines(roads: pd.DataFrame, i: np.ndarray):
    """線（番号 i）の、始点・まん中・終点を結んだ折れ線。"""
    _, shapely = transit._geo()
    v = roads[["x1", "y1", "xm", "ym", "x2", "y2"]].to_numpy()[i] / SCALE
    return shapely.linestrings(v.reshape(-1, 3, 2))


def _along_bare_highways(roads: pd.DataFrame, kind: np.ndarray, highways) -> tuple[np.ndarray, np.ndarray]:
    """高速道路データの線のうち、近くに高速道路・自動車専用道路に当たる線がないところに沿う、国道・県道・市区町村道（番号）と速さの種類。

    のと里山海道・みちのく有料道路や、高速自動車国道でも N13 では国道・県道・市区町村道に分類される区間を拾う。
    """
    gpd, shapely = transit._geo()
    to_kind = np.array([0, 0, 1, 1, 1, 2, 1], dtype="int8")
    cat = highways["category"].to_numpy()
    found, kinds = [], []
    cell = lambda lon, lat: np.floor(lon * 100).astype(np.int64) * 100_000 + np.floor(lat * 100).astype(np.int64)  # noqa: E731
    x, y = roads["xm"].to_numpy() / SCALE, roads["ym"].to_numpy() / SCALE
    ordinary = (roads["road_class"].to_numpy() != 4) & (roads["width"].to_numpy() >= 3) & (kind > 3)  # 幅5.5m以上（側道を除くため）
    for lo0 in range(120, 156, 3):
        here = highways.cx[lo0:lo0 + 3, :]
        if not len(here):
            continue
        crs = transit.local_crs(lo0 + 1.5)
        hi = here.index.to_numpy()
        lines = here.to_crs(crs).geometry.to_numpy()
        n = np.maximum((shapely.length(lines) // 100).astype(int), 1)
        li = np.repeat(np.arange(len(lines)), n + 1)
        frac = np.concatenate([np.linspace(0, 1, m + 1) for m in n])
        pts = shapely.line_interpolate_point(lines[li], frac, normalized=True)
        ll = gpd.GeoSeries(pts, crs=crs).to_crs(transit.CRS)
        plon, plat = ll.x.to_numpy(), ll.y.to_numpy()
        around = np.unique(np.concatenate([cell(plon + dx * 0.01, plat + dy * 0.01) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]))
        near = np.flatnonzero((x >= lo0 - 0.05) & (x < lo0 + 3.05) & ((kind >= 0) & (kind <= 3) | ordinary))
        near = near[np.isin(cell(x[near], y[near]), around)]
        fast = near[(kind[near] >= 0) & (kind[near] <= 3)]
        bare = np.ones(len(pts), dtype=bool)
        if len(fast):
            f = gpd.GeoSeries(_polylines(roads, fast), crs=transit.CRS).to_crs(crs).to_numpy()
            (pi, _), _ = shapely.STRtree(f).query_nearest(pts, max_distance=HIGHWAY_NEAR_M, return_distance=True, all_matches=False)
            bare[pi] = False
        side = near[ordinary[near]]
        if not bare.any() or not len(side):
            continue
        mid = gpd.GeoSeries(shapely.points(x[side], y[side]), crs=transit.CRS).to_crs(crs).to_numpy()
        (pi, gi), _ = shapely.STRtree(lines).query_nearest(mid, max_distance=EXPRESSWAY_NEAR_M, return_distance=True, all_matches=False)
        (qi, bi), _ = shapely.STRtree(pts).query_nearest(mid[pi], return_distance=True, all_matches=False)
        ok = np.zeros(len(pi), dtype=bool)
        ok[qi] = bare[bi]
        ok &= _same_direction(shapely, lines[gi], mid[pi], roads["azimuth"].to_numpy()[side[pi]])
        found.append(side[pi[ok]])
        kinds.append(to_kind[cat[hi[gi[ok]]]])
    if not found:
        return np.zeros(0, dtype=np.int64), np.zeros(0, dtype="int8")
    return np.concatenate(found), np.concatenate(kinds)


def missing_highways(roads: pd.DataFrame, kind: np.ndarray, highways) -> tuple[pd.DataFrame, np.ndarray]:
    """高速道路データにあって、道路データに線のない区間（道路データのあとに開通した区間など）の線（roads と同じ列）と速さの種類。

    区間の8割以上で、150m 以内に高速道路・自動車専用道路に当たる線がないもの。両端は、300m 以内の高速道路・自動車専用道路の節点、
    なければ 500m 以内の幅5.5m以上の道の節点に、短い線でつなぐ。どちらもない区間は使わない。途中の出入口は考えない。
    """
    from scipy.spatial import cKDTree

    gpd, shapely = transit._geo()
    to_kind = np.array([0, 0, 1, 1, 1, 2, 1], dtype="int8")
    x, y = roads["xm"].to_numpy() / SCALE, roads["ym"].to_numpy() / SCALE
    is_fast = (kind >= 0) & (kind <= 3)
    wide = ~is_fast & (roads["width"].to_numpy() >= 3)
    cx = highways.geometry.representative_point().x.to_numpy()
    rows, kinds = [], []
    for lo0 in range(120, 156, 3):
        here = highways[(cx >= lo0) & (cx < lo0 + 3)]
        if not len(here):
            continue
        crs = transit.local_crs(lo0 + 1.5)
        fast = np.flatnonzero(is_fast & (x > lo0 - 1.5) & (x < lo0 + 4.5))
        if not len(fast):
            continue
        tree = shapely.STRtree(gpd.GeoSeries(_polylines(roads, fast), crs=transit.CRS).to_crs(crs).to_numpy())
        for line, cat in zip(here.to_crs(crs).geometry.to_numpy(), here["category"].to_numpy(), strict=True):
            n = int(shapely.length(line) // 100)
            if line.geom_type != "LineString" or n < 5:
                continue
            q = shapely.line_interpolate_point(line, np.linspace(0, 1, n + 1), normalized=True)
            near = tree.query_nearest(q, max_distance=HIGHWAY_NEAR_M, all_matches=False)[0]
            if len(np.unique(near)) > 0.2 * len(q):
                continue
            ends = gpd.GeoSeries([q[0], q[-1]], crs=crs).to_crs(transit.CRS)
            joint = []
            for pt in ends:
                for mask, limit in ((is_fast, 0.3), (wide, 0.5)):
                    i = np.flatnonzero(mask & (np.abs(x - pt.x) < 0.1) & (np.abs(y - pt.y) < 0.1))
                    nx = np.r_[roads["x1"].to_numpy()[i], roads["x2"].to_numpy()[i]]
                    ny = np.r_[roads["y1"].to_numpy()[i], roads["y2"].to_numpy()[i]]
                    if not len(nx):
                        continue
                    d, j = cKDTree(_xyz(nx / SCALE, ny / SCALE)).query(_xyz(np.array([pt.x]), np.array([pt.y])))
                    if d[0] <= limit:
                        joint.append((int(nx[j[0]]), int(ny[j[0]]), float(d[0]), mask is is_fast))
                        break
            if len(joint) < 2 or joint[0][:2] == joint[1][:2]:
                continue
            mid = gpd.GeoSeries([q[len(q) // 2]], crs=crs).to_crs(transit.CRS).iloc[0]
            at = [(round(pt.x * SCALE), round(pt.y * SCALE)) for pt in ends]
            rows.append((*at[0], *at[1], round(mid.x * SCALE), round(mid.y * SCALE), 0, shapely.length(line) / 1000, 4, 3, 1))
            kinds.append(to_kind[cat])
            for (px, py), (jx, jy, d, to_fast) in zip(at, joint, strict=True):
                rows.append((px, py, jx, jy, (px + jx) // 2, (py + jy) // 2, 0, d, 4 if to_fast else 3, 3, 1))
                kinds.append(to_kind[cat] if to_fast else 6)
    cols = ["x1", "y1", "x2", "y2", "xm", "ym", "azimuth", "km", "road_class", "width", "toll"]
    return pd.DataFrame(rows, columns=cols).astype({c: roads[c].dtype for c in cols}), np.array(kinds, dtype="int8")


def _same_direction(shapely, line: np.ndarray, pt: np.ndarray, azimuth: np.ndarray) -> np.ndarray:
    """線 line の、点 pt にいちばん近いところの向きが、azimuth と EXPRESSWAY_ANGLE 度以内で同じか。"""
    at = shapely.line_locate_point(line, pt)
    b, f = shapely.line_interpolate_point(line, np.maximum(at - 15, 0)), shapely.line_interpolate_point(line, at + 15)
    az = np.degrees(np.arctan2(shapely.get_y(f) - shapely.get_y(b), shapely.get_x(f) - shapely.get_x(b))) % 180
    diff = np.abs(az - azimuth) % 180
    return np.minimum(diff, 180 - diff) <= EXPRESSWAY_ANGLE


def motorway_links() -> pd.DataFrame:
    """高速道路データ（N06）にない自動車専用道路に当たる、N13 の線のまん中の点（reference/MOTORWAY_TABLE の列 xm・ym）。"""
    f = paths.REFERENCE / MOTORWAY_TABLE
    return pd.read_csv(f, usecols=["xm", "ym"]) if f.exists() else pd.DataFrame({"xm": [], "ym": []}, dtype="int64")


def road_kinds(roads: pd.DataFrame, highways, extra: pd.DataFrame | None = None) -> np.ndarray:
    """線ごとの、速さの種類（SPEED_KINDS の番号、幅3m未満は -1）。

    - 道路分類「高速自動車国道等」（4）：近くの高速道路データの種別で、高速自動車国道・自動車専用道路・指定都市高速道路に分ける。
      近くになければ高速道路の平均
    - 国道（1）で、高速道路データの自動車専用道路（種別 2・3・4・6）に沿うもの：自動車専用道路
    - 国道・県道・市区町村道（幅5.5m以上）で、高速道路データの線のうち、上の2つに当たる線が近くにないところに沿うもの：その種別の速さ
    - extra（高速道路データにない自動車専用道路の線のまん中の点、motorway_links）に当たるもの：自動車専用道路
    - ほか：国道、都道府県道、市区町村道など（その他の道も）
    """
    _, shapely = transit._geo()
    cls, width = roads["road_class"].to_numpy(), roads["width"].to_numpy()
    kind = np.select([cls == 4, cls == 1, cls == 2, width == 1], [3, 4, 5, -1], 6).astype("int8")
    if highways is None or not len(highways):
        return kind
    cat = highways["category"].to_numpy()
    to_kind = np.array([0, 0, 1, 1, 1, 2, 1], dtype="int8")  # 種別 1〜6
    for lo0 in range(120, 156, 3):  # 経度3度ごとに横メルカトル図法で
        near_any = np.flatnonzero((cls == 4) | (cls == 1))
        lon = roads["xm"].to_numpy()[near_any] / SCALE
        near_any = near_any[(lon >= lo0) & (lon < lo0 + 3)]
        if not len(near_any):
            continue
        crs = transit.local_crs(lo0 + 1.5)
        hx = highways.to_crs(crs).geometry.to_numpy()
        pts = transit._geo()[0].GeoSeries(shapely.points(roads["xm"].to_numpy()[near_any] / SCALE, roads["ym"].to_numpy()[near_any] / SCALE),
                                          crs=transit.CRS).to_crs(crs).to_numpy()
        # 高速自動車国道等：いちばん近い線の種別
        four = cls[near_any] == 4
        if four.any():
            (pi, hi), _ = shapely.STRtree(hx).query_nearest(pts[four], max_distance=HIGHWAY_NEAR_M, return_distance=True, all_matches=False)
            kind[near_any[four][pi]] = to_kind[cat[hi]]
        # 国道：自動車専用道路に沿うもの
        auto = np.flatnonzero(np.isin(cat, (2, 3, 4, 6)))
        one = np.flatnonzero(cls[near_any] == 1)
        if len(auto) and len(one):
            (pi, hi), _ = shapely.STRtree(hx[auto]).query_nearest(pts[one], max_distance=EXPRESSWAY_NEAR_M, return_distance=True, all_matches=False)
            if len(pi):
                ok = _same_direction(shapely, hx[auto][hi], pts[one][pi], roads["azimuth"].to_numpy()[near_any[one][pi]])
                kind[near_any[one][pi[ok]]] = 1
    i, k = _along_bare_highways(roads, kind, highways.reset_index(drop=True))
    kind[i] = k
    if extra is not None and len(extra):
        key = lambda d: d["xm"].to_numpy(np.int64) << 32 | d["ym"].to_numpy(np.int64)  # noqa: E731
        hit = np.isin(key(roads), key(extra))
        kind[hit & ((kind < 0) | (kind > 3))] = 1
    return kind


def _mesh_totals(code: np.ndarray, pop: pd.Series) -> tuple[np.ndarray, np.ndarray]:
    """メッシュ（番号）ごとの人口の合計。県境のメッシュは、両方の県のファイルの値を足す。"""
    t = pd.Series(pd.to_numeric(pop).fillna(0).to_numpy()).groupby(code).sum()
    return t.index.to_numpy(), t.to_numpy()


def municipality_at(x: np.ndarray, y: np.ndarray, mesh_lon: np.ndarray, mesh_lat: np.ndarray, mesh_muni: np.ndarray) -> np.ndarray:
    """点（座標の整数）の市区町村。1km ほどの格子ごとに、いちばん近い（人の住む）500mメッシュの市区町村を当てる。"""
    from scipy.spatial import cKDTree

    cell = (np.asarray(x, dtype=np.int64) // 125_000) << 32 | (np.asarray(y, dtype=np.int64) // 83_333)
    u, inv = np.unique(cell, return_inverse=True)
    lon, lat = ((u >> 32) + 0.5) * 125_000 / SCALE, ((u & 0xFFFFFFFF) + 0.5) * 83_333 / SCALE
    _, i = cKDTree(_xyz(mesh_lon, mesh_lat)).query(_xyz(lon, lat))
    return np.asarray(mesh_muni)[i][inv]


# ---- 道路網 -------------------------------------------------------------------------------------------------

class Network:
    """道路の線から作った網。節点の座標（x・y、整数）、辺（線ごとの節点の番号 a・b）、載せてよい節点（usable）。"""

    def __init__(self, roads: pd.DataFrame, kind: np.ndarray):
        from scipy.sparse import coo_matrix, csgraph

        base_x, base_y = 1_200_000_000, 200_000_000
        n = len(roads)
        key = np.empty(2 * n, dtype=np.int64)
        key[:n] = (roads["x1"].to_numpy(np.int64) - base_x) << 29 | (roads["y1"].to_numpy(np.int64) - base_y)
        key[n:] = (roads["x2"].to_numpy(np.int64) - base_x) << 29 | (roads["y2"].to_numpy(np.int64) - base_y)
        u, inv = np.unique(key, return_inverse=True)
        del key
        self.x = ((u >> 29) + base_x).astype("int32")
        self.y = ((u & ((1 << 29) - 1)) + base_y).astype("int32")
        self.a, self.b = inv[:n].astype("int32"), inv[n:].astype("int32")
        self.n, self.km = len(u), roads["km"].to_numpy("float32")
        g = coo_matrix((np.ones(n, dtype=bool), (self.a, self.b)), shape=(self.n, self.n)).tocsr()
        _, comp = csgraph.connected_components(g, directed=False)
        del g
        comp_km = np.bincount(comp[self.a], weights=self.km)
        ordinary = (kind > 2) | (kind == -1)  # 高速道路・自動車専用道路を除く
        ordinary &= (kind != 3) & (roads["width"].to_numpy() >= 2)
        ok = np.zeros(self.n, dtype=bool)
        ok[self.a[ordinary]] = True
        ok[self.b[ordinary]] = True
        self.usable = ok & (comp_km[comp] >= MIN_COMPONENT_KM)
        self.component, self.component_km = comp, comp_km

    @property
    def lon(self) -> np.ndarray:
        return self.x / SCALE

    @property
    def lat(self) -> np.ndarray:
        return self.y / SCALE

    def graph(self, minutes: np.ndarray):
        """辺の時間（分）の行列。同じ節点の組に線が2本以上あれば、短いほうを使う（0 の辺は0.001分にする）。"""
        from scipy.sparse import csr_matrix

        i, j = np.minimum(self.a, self.b).astype(np.int64), np.maximum(self.a, self.b).astype(np.int64)
        w = np.maximum(np.asarray(minutes, dtype="float64"), 0.001)
        keep = np.flatnonzero(i != j)
        pair = i[keep] << 32 | j[keep]
        order = np.lexsort((w[keep], pair))
        pair = pair[order]
        first = np.r_[True, pair[1:] != pair[:-1]]
        sel = keep[order[first]]
        return csr_matrix((w[sel], (i[sel], j[sel])), shape=(self.n, self.n))

    def snap(self, lon: np.ndarray, lat: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """点ごとに、いちばん近い載せてよい節点の番号と距離（km）。"""
        from scipy.spatial import cKDTree

        if not hasattr(self, "_tree"):
            self._nodes = np.flatnonzero(self.usable)
            self._tree = cKDTree(_xyz(self.lon[self._nodes], self.lat[self._nodes]))
        d, i = self._tree.query(_xyz(lon, lat))
        return self._nodes[i], d


def nearest_minutes(graph, sources: np.ndarray, limit: float = MAX_MINUTES) -> np.ndarray:
    """いちばん近い出発点（病院）から、すべての節点までの時間（分）。limit をこえるところと、つながらないところは inf。"""
    from scipy.sparse import csgraph

    return csgraph.dijkstra(graph, directed=False, indices=np.unique(sources), min_only=True, limit=limit)


def mesh_shares(codes: np.ndarray, net: Network, minutes: dict[str, np.ndarray]) -> pd.DataFrame:
    """500mメッシュ（番号の配列）ごとの、時間内に届く節点の割合（share_<target><limit>）と、節点の時間の中央値（min_<target>）。

    basis：「道路」（メッシュの中に節点がある）、「近くの道路」（なければ、中心から1km以内のいちばん近い節点）、「道路なし」（届かないとみなす）。
    """
    codes = np.unique(np.asarray(codes, dtype=np.int64))
    node = np.flatnonzero(net.usable)
    mc = mesh500_code(net.lon[node], net.lat[node])
    pos = np.searchsorted(codes, mc)
    pos[pos == len(codes)] = 0
    hit = codes[pos] == mc
    node, pos = node[hit], pos[hit]
    n = np.bincount(pos, minlength=len(codes))
    out = pd.DataFrame({"mesh_id": codes, "nodes": n})
    basis = np.where(n > 0, "道路", "道路なし").astype(object)
    empty = np.flatnonzero(n == 0)
    near_node = np.zeros(0, dtype=np.int64)
    if len(empty):
        i, d = net.snap(*mesh500_center(codes[empty]))
        ok = d <= MESH_SNAP_KM
        empty, near_node = empty[ok], i[ok]
        basis[empty] = "近くの道路"
    out["basis"] = basis
    for t, m in minutes.items():
        mm = m[node].astype("float64")
        for lim in LIMITS:
            for v, ratio in VARIANTS.items():
                s = np.bincount(pos, weights=mm * ratio <= lim, minlength=len(codes)) / np.maximum(n, 1)
                s[empty] = m[near_node] * ratio <= lim
                out[f"share_{t}{lim}{v}"] = s
        med = pd.Series(np.where(np.isfinite(mm), mm, 9999.0)).groupby(pos).median().reindex(range(len(codes))).to_numpy(copy=True)
        med[empty] = np.where(np.isfinite(m[near_node]), m[near_node], 9999.0)
        out[f"min_{t}"] = np.where(med >= 9999, np.nan, med)
    return out


# ---- メッシュの人口を市区町村に分ける --------------------------------------------------------------------------

def mesh_population(mesh: pd.DataFrame) -> pd.DataFrame:
    """メッシュの、年ごとの人口（総数・65歳以上・75歳以上）。秘匿（HITOKU「*」）のメッシュの年齢別は、合算先の割合を当てる。"""
    m = mesh.reset_index(drop=True)
    out = m[["pref_code", "mesh_id", "shicode"]].copy()
    key = pd.MultiIndex.from_arrays([m["pref_code"], m["mesh_id"]])
    for y in YEARS:
        hid = (m[f"hitoku_{y}"] == "*").to_numpy()
        grp = pd.MultiIndex.from_arrays([m["pref_code"], np.where(hid, m[f"gassan_{y}"], m["mesh_id"])])
        v = pd.DataFrame({c: m[f"{c}_{y}"].to_numpy() for c in ("pop", "pop65", "pop75")}, index=key).reindex(grp)
        den = v["pop"].where(v["pop"] > 0).to_numpy()
        own = m[f"own_{y}"].fillna(0).to_numpy(dtype=float)
        out[f"pop_{y}"] = own
        for c in ("pop65", "pop75"):
            out[f"{c}_{y}"] = own * np.nan_to_num(v[c].to_numpy() / den)
    return out


def split_weights(mesh: pd.DataFrame, pieces: pd.DataFrame) -> pd.DataFrame:
    """境界をまたぐメッシュを市区町村に分ける重み（列 pref_code・mesh_id・code5・weight）。

    重みは、メッシュの中の、その市区町村に住む人（pieces：町丁字の人口を面積でメッシュに分けたもの）の比。なければ等分。
    浜通り地域（07999）は、13市町村のどれかに分ける。
    """
    from .demand import HAMADORI, HAMADORI_CODE

    codes = mesh["shicode"].str.split("_").apply(lambda cs: sorted({x for c in cs for x in (HAMADORI if c == HAMADORI_CODE else [c])}))
    d = mesh[["pref_code", "mesh_id"]].assign(code5=codes, n=codes.str.len()).explode("code5")
    d["code5"], _ = areas.to_current(d["code5"])
    d = d.drop_duplicates(["pref_code", "mesh_id", "code5"])
    p = pieces.groupby(["mesh_id", "code5"])["pop"].sum()
    d["w"] = p.reindex(pd.MultiIndex.from_arrays([d["mesh_id"], d["code5"]])).fillna(0).to_numpy()
    g = d.groupby(["pref_code", "mesh_id"])["w"]
    tot, n = g.transform("sum"), g.transform("size")
    d["weight"] = np.where(tot > 0, d["w"] / tot.where(tot > 0), 1 / n)
    return d[["pref_code", "mesh_id", "code5", "weight"]].reset_index(drop=True)


def small_area_pieces(pref: str, mesh) -> pd.DataFrame:
    """町丁字の地図（site/small_area、令和7年国勢調査の人口）を、境界をまたぐメッシュ（GeoDataFrame）で切り、人口を面積で分けた表。"""
    gpd, shapely = transit._geo()
    g = gpd.read_file(paths.SITE / "small_area" / f"{pref}.topo.json", layer="areas")
    v = pd.read_csv(paths.SITE / "small_area" / f"{pref}.csv", dtype={"code": str, "municipality_code": str}, encoding="utf-8-sig")
    g = g.merge(v[["code", "municipality_code", "pop_total"]], left_on="id", right_on="code", how="inner")
    geom = shapely.make_valid(np.asarray(g.geometry.to_numpy(), dtype=object))
    cells = np.asarray(mesh.geometry.to_numpy(), dtype=object)
    if not len(cells) or not len(geom):
        return pd.DataFrame(columns=["mesh_id", "code5", "pop"])
    ci, gi = shapely.STRtree(geom).query(cells, predicate="intersects")
    a = shapely.area(shapely.intersection(geom[gi], cells[ci]))
    whole = shapely.area(geom)[gi]
    pop = pd.to_numeric(g["pop_total"]).fillna(0).to_numpy()[gi]
    return pd.DataFrame({"mesh_id": mesh["mesh_id"].to_numpy()[ci], "code5": g["municipality_code"].to_numpy()[gi],
                         "pop": pop * a / np.where(whole > 0, whole, 1)})


def load_mesh(pref: str):
    """1つの都道府県のファイルのメッシュ（形と人口）。"""
    gpd, shapely = transit._geo()
    f = paths.PROCESSED / f"{MESH}.parquet"
    if not f.exists():
        raise SystemExit(f"{f.relative_to(paths.ROOT)} がありません。先に chiiki-od fetch {MESH} --from-dir <フォルダ> と convert を実行してください")
    cols = ["pref_code", "mesh_id", "shicode", *[f"{c}_{y}" for y in YEARS for c in ("pop", "own", "pop65", "pop75", "hitoku", "gassan")], "geometry"]
    m = pd.read_parquet(f, columns=cols, filters=[("pref_code", "==", pref)])
    for c in ["pref_code", "mesh_id", "shicode", *[f"{c}_{y}" for y in YEARS for c in ("hitoku", "gassan")]]:
        m[c] = m[c].astype("string").fillna("").astype(object)
    return gpd.GeoDataFrame(m.drop(columns="geometry"), geometry=shapely.from_wkb(m["geometry"].to_numpy()), crs=transit.CRS)


# ---- まとめ（chiiki-od drive-time） ---------------------------------------------------------------------------

def target_hospitals() -> pd.DataFrame:
    """急性期病院A・Bの目安の病院と位置（列 od_facility_code・facility_name・target（A・B）・lat・lon）。"""
    f = pd.read_csv(paths.SITE / "results" / FACILITY_RESULT, dtype=str, encoding="utf-8-sig", keep_default_na=False)
    f["target"] = f["acute_ab"].str[:1]
    f = f[f["target"].isin(["A", "B"])]
    loc = pd.read_csv(paths.REFERENCE / LOCATION_TABLE, dtype={"od_facility_code": str, "pref_code": str}).set_index("od_facility_code")
    if miss := sorted(set(f["od_facility_code"]) - set(loc.index[loc["lat"].notna()])):
        raise ValueError(f"reference/{LOCATION_TABLE} に位置のない病院が {len(miss)} あります（{', '.join(miss[:5])}）。scripts/make_hospital_locations.py で作り直してください")
    h = f[["od_facility_code", "area_name", "target"]].rename(columns={"area_name": "facility_name"}).reset_index(drop=True)
    h[["lat", "lon"]] = loc.loc[h["od_facility_code"], ["lat", "lon"]].to_numpy(dtype=float)
    return h


def solve(say=print) -> dict:
    """全国の道路網を作り、いちばん近い病院までの時間（分）を節点ごとに求める。"""
    hosp = target_hospitals()
    roads = pd.read_parquet(paths.PROCESSED / f"{ROADS}.parquet")
    meshes = [load_mesh(f"{i:02d}") for i in range(1, 48)]
    mesh = pd.concat([m[["mesh_id", "shicode", "pop_2025"]] for m in meshes], ignore_index=True)
    mcode = mesh["mesh_id"].astype(np.int64).to_numpy()
    mlon, mlat = mesh500_center(mcode)
    mmuni, _ = areas.to_current(mesh["shicode"].str[:5])  # 境界をまたぐメッシュは、先に書かれた市区町村
    say(f"道路 {len(roads):,} 線、メッシュ {len(mlon):,}、病院 {len(hosp):,}（A {(hosp['target'] == 'A').sum()}）")
    highways = transit._read_geo(HIGHWAYS)
    kind = road_kinds(roads, highways, motorway_links())
    new, new_kind = missing_highways(roads, kind, highways)
    say(f"高速道路データにあって道路データにない区間 {len(new) // 3}（{new['km'].sum():.1f}km）を足した")
    roads, kind = pd.concat([roads, new], ignore_index=True), np.r_[kind, new_kind]
    muni = municipality_at(roads["xm"].to_numpy(), roads["ym"].to_numpy(), mlon, mlat, mmuni.astype("int32").to_numpy())
    built = built_up_links(roads, *_mesh_totals(mcode, mesh["pop_2025"]))
    kmh = link_kmh(kind, roads["width"].to_numpy(), muni, built)
    minutes = roads["km"].to_numpy(dtype=float) / kmh * 60
    km_by_kind = {("narrow" if k < 0 else SPEED_KINDS[k]): round(float(roads["km"].to_numpy()[kind == k].sum()), 1) for k in np.unique(kind)}
    del muni, built, kmh, mesh
    say(f"速さを当てた（長さ km：{km_by_kind}）")
    net = Network(roads, kind)
    del roads
    say(f"道路網：節点 {net.n:,}、載せてよい節点 {int(net.usable.sum()):,}、つながった道 {len(net.component_km):,}（最長 {net.component_km.max() / net.km.sum() * 100:.1f}％）")
    graph = net.graph(minutes)
    node, dist = net.snap(hosp["lon"].to_numpy(), hosp["lat"].to_numpy())
    hosp["node"], hosp["node_km"] = node, dist
    say(f"病院から道の節点まで：中央値 {np.median(dist) * 1000:.0f}m、最大 {dist.max() * 1000:.0f}m（{hosp['facility_name'].iat[int(dist.argmax())]}）")
    mins = {"a": nearest_minutes(graph, node[(hosp["target"] == "A").to_numpy()]), "ab": nearest_minutes(graph, node)}
    say("A、A・B の病院からの探索が終わった")
    return {"hospitals": hosp, "meshes": meshes, "network": net, "graph": graph, "kind": kind, "minutes": mins, "km_by_kind": km_by_kind}


def mesh_table(meshes: list, net: Network, minutes: dict[str, np.ndarray]) -> pd.DataFrame:
    """メッシュ × 市区町村ごとの、人口と時間内に届く割合の表。"""
    shares = mesh_shares(np.concatenate([m["mesh_id"].astype(np.int64).to_numpy() for m in meshes]), net, minutes).set_index("mesh_id")
    frames = []
    for m in meshes:
        multi = m[m["shicode"].str.contains("_|07999")]
        w = split_weights(m, small_area_pieces(str(m["pref_code"].iat[0]), multi[["mesh_id", "geometry"]]))
        d = w.merge(mesh_population(m).drop(columns="shicode"), on=["pref_code", "mesh_id"], validate="many_to_one")
        d[POPS] = d[POPS].mul(d["weight"], axis=0)
        frames.append(d)
    out = pd.concat(frames, ignore_index=True)
    s = shares.loc[out["mesh_id"].astype(np.int64)].reset_index(drop=True)
    return pd.concat([out, s.drop(columns="nodes")], axis=1).sort_values(["pref_code", "code5", "mesh_id"]).reset_index(drop=True)


def build() -> Path:
    """いちばん近い病院までの時間を求め、メッシュ × 市区町村ごとの表（data/processed/drive_time.parquet）を書く。"""
    import json
    import time

    from . import manifest
    from .convert import write_parquet

    t0 = time.time()

    def say(msg: str) -> None:
        print(f"[{time.time() - t0:4.0f}秒] {msg}", flush=True)

    r = solve(say)
    hosp, net = r["hospitals"], r["network"]
    out = mesh_table(r["meshes"], net, r["minutes"])
    dest = paths.PROCESSED / f"{OUTPUT}.parquet"
    inputs = {d: {k: v.get("sha256") for k, v in manifest.load(d).get("files", {}).items()} for d in (ROADS, HIGHWAYS, MESH)}
    meta = {"generated_at": manifest.now(), "tool": "chiiki-od drive-time", "hospitals": {k: int(v) for k, v in hosp["target"].value_counts().items()},
            "nodes": net.n, "edges": len(net.a), "km_by_kind": r["km_by_kind"], "inputs": json.dumps(inputs, ensure_ascii=False)}
    write_parquet(out, dest, meta)
    for y in YEARS:
        t = out[f"pop_{y}"].sum()
        say(f"{y}年 {t:,.0f}人：" + "、".join(f"{TARGETS[k]}まで{lim}分 {(out[f'share_{k}{lim}'] * out[f'pop_{y}']).sum() / t * 100:.1f}％" for k in TARGETS for lim in LIMITS))
    b = out.groupby("basis")["pop_2025"].sum()
    say("道の節点の取り方（2025年の人口）：" + "、".join(f"{k} {v:,.0f}" for k, v in b.items()))
    print(f"保存しました: {dest.relative_to(paths.ROOT)}（{len(out):,}行）")
    return dest


# ---- 指標（時間内に住む人口の割合） ---------------------------------------------------------------------------

# 市区町村の人口を合わせる先：公開している指標の結果（列の名前 → POPS の名前）
CONTROLS = {"near_transit_pop_share.csv": {"pop_total": "pop_2025", "pop_65plus": "pop65_2025"},
            "population_projection_2040.municipality.csv": {"pop_2040": "pop_2040", "pop_65plus_2040": "pop65_2040", "pop_75plus_2040": "pop75_2040"}}
USED = ["pop_2025", "pop65_2025", "pop_2040", "pop65_2040", "pop75_2040"]


def load_table(sample: bool = False) -> pd.DataFrame:
    """メッシュ × 市区町村ごとの表（chiiki-od drive-time の出力）。"""
    if sample:
        return pd.read_csv(paths.FIXTURES / "drive_time_sample.csv", dtype={"pref_code": str, "mesh_id": str, "code5": str})
    f = paths.PROCESSED / f"{OUTPUT}.parquet"
    if not f.exists():
        raise FileNotFoundError(f"{f.relative_to(paths.ROOT)} がありません。先に chiiki-od drive-time を実行してください")
    return pd.read_parquet(f)


def load_control(sample: bool = False) -> pd.DataFrame:
    """市区町村（政令市は市）ごとの人口。2025年は令和7年国勢調査（指標 near_transit_pop_share の結果）、
    2040年は社人研の推計（指標 population_projection_2040 の結果）。列は code5 と USED。"""
    if sample:
        return pd.read_csv(paths.FIXTURES / "drive_time_population_sample.csv", dtype={"code5": str})
    out = None
    for name, cols in CONTROLS.items():
        d = pd.read_csv(paths.SITE / "results" / name, dtype={"area_code": str}, encoding="utf-8-sig").set_index("area_code")
        d = d[list(cols)].rename(columns=cols).astype(float)
        out = d if out is None else out.join(d, how="outer")
    return out.rename_axis("code5").reset_index()


def _pct(num: pd.Series, den: pd.Series) -> pd.Series:
    d = den.astype("Float64")
    return (num.astype("Float64") / d.where(d > 0) * 100).round(1)


def municipal(table: pd.DataFrame, control: pd.DataFrame, shares: list[str]) -> tuple[pd.DataFrame, list[str]]:
    """市区町村（政令市は区、いまのコード）ごとの人口（USED）と、shares の列ごとの「時間内に住む人口」（in_<share>_<人口>）。

    人口の合計を control（市区町村、政令市は市）に合わせる。メッシュの人口が0で control の人口がある市区町村は、メッシュの割合の平均を当てる。
    """
    from . import codes

    d = table.copy()
    d["code5"], notes = areas.to_current(d["code5"])
    cols = []
    for s in shares:
        for p in USED:
            d[f"in_{s}_{p}"] = d[f"share_{s}"] * d[p]
            cols.append(f"in_{s}_{p}")
    d["no_road"] = d["pop_2025"].where(d["basis"] == "道路なし", 0.0)
    m = d.groupby("code5")[[*USED, *cols, "no_road"]].sum()
    mean = d.groupby("code5")[[f"share_{s}" for s in shares]].mean()
    city = pd.Series([codes.ward_to_city(c) for c in m.index], index=m.index)
    c = control.set_index("code5")[USED]
    if miss := sorted(set(city) - set(c.index)):
        raise ValueError(f"人口の表にない市区町村があります：{', '.join(miss[:5])}")
    if miss := sorted(set(c.index) - set(city)):
        raise ValueError(f"メッシュのない市区町村があります：{', '.join(miss[:5])}")
    total = m.groupby(city)[USED].sum()
    gaps, zero = {}, []
    for p in USED:
        f = c[p] / total[p].where(total[p] > 0)
        gaps[p] = (total[p] / c[p].where(c[p] > 0) - 1).abs()
        for code in f.index[f.isna() & (c[p].reindex(f.index) > 0)]:  # メッシュでは人口が0
            zero.append(code)
            one = city.index[city == code]
            for k in one:
                m.at[k, p] = c.at[code, p] / len(one)
                for s in shares:
                    m.at[k, f"in_{s}_{p}"] = m.at[k, p] * mean.at[k, f"share_{s}"]
        fac = city.map(f).fillna(1)
        for col in (p, *[f"in_{s}_{p}" for s in shares], *(["no_road"] if p == "pop_2025" else [])):
            m[col] = m[col] * fac
    notes.append("市区町村ごとの人口を、2025年は令和7年国勢調査、2040年は社人研の推計に合わせた（合わせる前の差の中央値は、"
                 f"2025年 {gaps['pop_2025'].median() * 100:.1f}％、2040年 {gaps['pop_2040'].median() * 100:.1f}％）")
    if zero:
        notes.append(f"メッシュでは人口が0の市区町村（{', '.join(sorted(set(zero)))}）は、その市区町村のメッシュの割合の平均を当てた")
    return m.reset_index(), notes


def pop_share(table: pd.DataFrame, control: pd.DataFrame, target: str, limit: int, unit: str,
              ward_level: bool = False) -> tuple[pd.DataFrame, list[str]]:
    """いちばん近い target（a・ab）の病院まで limit 分以内に住む人口 ÷ 人口 × 100（％）。

    列：area_code・area_name・pop_within・pop_2025・within_pct・65歳以上の同じ組・2040年の総数と65歳以上・75歳以上の同じ組・
    within_slow_pct・within_fast_pct（所要時間が1割長い・短いとき）・ほかの病院と時間の組み合わせの割合（within_<target><limit>_pct）・
    no_road_pct（道路につながらない人の割合）。割合は、書いていなければ2025年の総数
    """
    from . import codes

    main = f"{target}{limit}"
    others = [f"{t}{m}" for t in TARGETS for m in LIMITS if f"{t}{m}" != main]
    shares = [main, f"{main}_slow", f"{main}_fast", *others]
    m, notes = municipal(table, control, shares)
    counts = [c for c in m.columns if c != "code5"]
    if unit == "municipality":
        key = m["code5"] if ward_level else m["code5"].map(codes.ward_to_city)
        res = m.assign(area_code=key).groupby("area_code", as_index=False)[counts].sum()
        ref = areas.koso_reference().set_index("municipality_code5")["municipality_name"].to_dict()
        cities = codes.designated_cities()
        res.insert(1, "area_name", res["area_code"].map(lambda c: cities.get(c) or ref.get(c)))
    elif unit in areas.AREA_UNITS:
        res, n = areas.to_unit(m.rename(columns={"code5": "municipality_code"}), counts, unit)
        notes += n
    else:
        raise ValueError(f"集計単位 {unit!r} には対応していません（{', '.join(areas.AREA_UNITS)}）")
    if (miss := res["area_name"].isna()).any():
        raise ValueError(f"名前の分からない地域があります：{', '.join(res.loc[miss, 'area_code'].head(5))}")
    out = res[["area_code", "area_name"]].copy()
    names = {"pop_2025": ("pop_within", "within_pct"), "pop65_2025": ("pop65_within", "within_65_pct"),
             "pop_2040": ("pop_within_2040", "within_2040_pct"), "pop65_2040": ("pop65_within_2040", "within_65_2040_pct"),
             "pop75_2040": ("pop75_within_2040", "within_75_2040_pct")}
    for p, (num, pct) in names.items():
        out[num] = res[f"in_{main}_{p}"].astype("Float64").round(0).astype("Int64")
        out[p] = res[p].astype("Float64").round(0).astype("Int64")
        out[pct] = _pct(res[f"in_{main}_{p}"], res[p])
    out["within_slow_pct"] = _pct(res[f"in_{main}_slow_pop_2025"], res["pop_2025"])
    out["within_fast_pct"] = _pct(res[f"in_{main}_fast_pop_2025"], res["pop_2025"])
    for o in others:
        out[f"within_{o}_pct"] = _pct(res[f"in_{o}_pop_2025"], res["pop_2025"])
    out["no_road_pct"] = _pct(res["no_road"], res["pop_2025"])
    total = out[["pop_within", "pop_2025"]].sum()
    notes.append(f"全国計 {total['pop_within'] / total['pop_2025'] * 100:.1f}（{len(out)} {areas.UNIT_WORDS[unit]}）")
    return out.sort_values("area_code").reset_index(drop=True), [*notes, *NOTES]
