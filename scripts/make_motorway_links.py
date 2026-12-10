"""reference/motorway_links_n13_2024.csv（高速道路データ N06 にない自動車専用道路に当たる、道路データ N13 の線）を作る。

N13 には、自動車専用道路かどうかの項目がない。N06 にない自動車専用道路（播但連絡道路、山陰近畿自動車道、日光宇都宮道路など）は、
次のように推定する。手で確かめたものではないので、1本ずつは正しくないことがある。

1. 令和3年度 全国道路・街路交通情勢調査の「自動車専用道路の別」が 1 の区間の長さ（reference/motorway_km_r3.csv）と、
   N06 で見分けた線の長さを市区町村ごとに比べ、足りない市区町村と、足りない長さを出す。
2. その市区町村の、幅5.5m以上の国道・県道（調査の道路種別に合うもの）のうち、交差点のない区間（次数2の節点だけでつながる線）が 400m 以上で、
   ほかの道と2か所以上、1kmあたり0.8か所以上、立体交差するものを候補にする。
3. 立体交差の多い順に、足りない長さ（×1.15＋0.5km）まで選ぶ。

    python scripts/make_motorway_links.py      # data/processed の N13・N06・500mメッシュが要る（1分、メモリ5GBほど）
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import shapely
from scipy.sparse import coo_matrix, csgraph

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from chiiki_od import areas, paths, transit  # noqa: E402
from chiiki_od import drive_time as dt  # noqa: E402

# 使わない区間（まん中の経度・緯度）：国道の山あいのトンネルなど、自動車専用道路でないもの
EXCLUDE = [(134.60, 35.43), (134.53, 35.51), (139.54, 36.72), (139.71, 36.82)]
# N06 で見分けられていて、上下線の数え方の違いで足りないように見える市区町村
SKIP = [26107, 26109, 27117]
CLASS = {"2": 2, "3": 1, "4": 2, "5": 2, "6": 2, "7": 3}  # 調査の道路種別 → N13 の道路分類


def shortage(roads: pd.DataFrame, kind: np.ndarray, muni: np.ndarray, census: pd.DataFrame) -> pd.Series:
    """市区町村ごとの、足りない自動車専用道路の長さ（km）。"""
    km = roads["km"].to_numpy()
    fast, other = (kind >= 0) & (kind <= 3), (kind >= 1) & (kind <= 3)
    d = pd.DataFrame({"all": census.groupby("code")["km"].sum(), "non1": census[census["road_type"] != "1"].groupby("code")["km"].sum(),
                      "net": pd.Series(km[fast]).groupby(muni[fast]).sum(), "netnon": pd.Series(km[other]).groupby(muni[other]).sum()}).fillna(0)
    d = d[(d["non1"] > 0) & ~d.index.isin(SKIP)]
    whole = (d["all"] - d["net"] > 2) & (d["net"] < 0.8 * d["all"])
    part = (d["non1"] - d["netnon"] > 1.5) & (d["netnon"] < 0.6 * d["non1"])
    gap = np.where(whole, np.minimum(d["all"] - d["net"], d["non1"]), d["non1"] - d["netnon"])
    gap = pd.Series(gap, index=d.index)[whole | part]
    return gap[gap > 0.5]


def main() -> None:
    roads = pd.read_parquet(paths.PROCESSED / f"{dt.ROADS}.parquet")
    kind = dt.road_kinds(roads, transit._read_geo(dt.HIGHWAYS))
    mesh = pd.read_parquet(paths.PROCESSED / f"{dt.MESH}.parquet", columns=["pref_code", "mesh_id", "shicode"])
    codes, _ = areas.to_current(mesh["shicode"].astype(str).str[:5])
    muni = dt.municipality_at(roads["xm"].to_numpy(), roads["ym"].to_numpy(), *dt.mesh500_center(mesh["mesh_id"].astype(np.int64).to_numpy()),
                              codes.astype("int32").to_numpy())
    census = pd.read_csv(paths.REFERENCE / "motorway_km_r3.csv", dtype={"municipality_code": str, "road_type": str})
    census["code"], _ = areas.to_current(census["municipality_code"])
    census["code"] = census["code"].astype(int)
    gap = shortage(roads, kind, muni, census)
    print(f"足りない市区町村 {len(gap)}、長さ {gap.sum():,.0f}km")

    net = dt.Network(roads, kind)
    degree = np.bincount(net.a, minlength=net.n) + np.bincount(net.b, minlength=net.n)
    cls, width = roads["road_class"].to_numpy(), roads["width"].to_numpy()
    cand = np.flatnonzero((width >= 3) & (cls != 4) & ~((kind >= 0) & (kind <= 3)))
    # 次数2の節点で隣り合う線どうしをつないで、交差点のない区間にまとめる
    ends, line = np.r_[net.a[cand], net.b[cand]], np.r_[np.arange(len(cand)), np.arange(len(cand))]
    keep = degree[ends] == 2
    order = np.argsort(ends[keep], kind="stable")
    ends, line = ends[keep][order], line[keep][order]
    same = np.flatnonzero(ends[1:] == ends[:-1])
    _, chain = csgraph.connected_components(
        coo_matrix((np.ones(len(same), dtype=bool), (line[same], line[same + 1])), shape=(len(cand), len(cand))), directed=False)
    km = roads["km"].to_numpy(dtype=float)
    long = np.bincount(chain, weights=km[cand]) >= 0.4
    pos = np.flatnonzero(np.isin(chain, np.unique(chain[np.isin(muni[cand], gap.index) & long[chain]])))
    i = cand[pos]

    # 立体交差：線が交わるのに、端点を共有しない
    xm, ym = roads["xm"].to_numpy(), roads["ym"].to_numpy()
    cell = lambda x, y: (x // 100_000).astype(np.int64) * 1_000_000 + (y // 100_000)  # noqa: E731
    around = np.unique(np.concatenate([cell(xm[i] + dx * 100_000, ym[i] + dy * 100_000) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]))
    near = np.flatnonzero(np.isin(cell(xm, ym), around))
    ci, gi = shapely.STRtree(dt._polylines(roads, near)).query(dt._polylines(roads, i), predicate="crosses")
    a, b = i[ci], near[gi]
    apart = (net.a[a] != net.a[b]) & (net.a[a] != net.b[b]) & (net.b[a] != net.a[b]) & (net.b[a] != net.b[b])
    t = pd.DataFrame({"chain": chain[pos], "i": i, "km": km[i], "cls": cls[i], "x": xm[i] / dt.SCALE, "y": ym[i] / dt.SCALE, "code": muni[i],
                      "cross": np.bincount(ci[apart], minlength=len(i))})
    q = t.groupby("chain").agg(km=("km", "sum"), cls=("cls", "median"), x=("x", "mean"), y=("y", "mean"), cross=("cross", "sum"),
                               code=("code", lambda s: s.mode()[0]))
    q = q[(q["km"] >= 0.4) & (q["cross"] >= 2) & (q["cross"] / q["km"] >= 0.8)]
    for x, y in EXCLUDE:
        q = q[(np.abs(q["x"] - x) > 0.01) | (np.abs(q["y"] - y) > 0.01)]
    ok = census[census["road_type"] != "1"].groupby("code")["road_type"].agg(lambda s: {CLASS[v] for v in s})
    picked = []
    for code, lack in gap.items():
        total = 0.0
        for r in q[(q["code"] == code) & q["cls"].isin(list(ok[code]))].sort_values("cross", ascending=False, kind="stable").itertuples():
            if total + r.km <= lack * 1.15 + 0.5:
                picked.append(r.Index)
                total += r.km
    out = t[t["chain"].isin(picked)]
    out = pd.DataFrame({"xm": xm[out["i"]], "ym": ym[out["i"]], "municipality_code": out["code"].map("{:05d}".format).to_numpy(), "km": out["km"].round(3).to_numpy()})
    out = out.sort_values(["municipality_code", "xm", "ym"])
    dest = paths.REFERENCE / dt.MOTORWAY_TABLE
    out.to_csv(dest, index=False, lineterminator="\n")
    print(f"保存しました: {dest.relative_to(paths.ROOT)}（{len(out):,}線、{out['km'].sum():,.0f}km、{out['municipality_code'].nunique()}市区町村）")


if __name__ == "__main__":
    main()
