"""到達圏（chiiki_od.drive_time と drive_60min_acute_a_pop_share・drive_30min_acute_ab_pop_share）を、合成の道路とサンプルで確かめる。"""

import numpy as np
import pandas as pd
import pytest

from chiiki_od import runner

gpd = pytest.importorskip("geopandas")
shapely = pytest.importorskip("shapely")
pytest.importorskip("scipy")

from chiiki_od import drive_time, transit  # noqa: E402

KX, KY = (float(v[0]) for v in drive_time._km_per_degree(np.array([32.8])))
LON, LAT = 130.7, 32.8


def _pt(x_km, y_km):
    return (LON + x_km / KX, LAT + y_km / KY)


def _roads(lines):
    """lines：[(点の列（km）, 道路分類, 幅員区分), ...]"""
    df = drive_time.line_table(np.array([shapely.LineString([_pt(*p) for p in pts]) for pts, _, _ in lines], dtype=object))
    df["road_class"] = np.array([c for _, c, _ in lines], dtype="int8")
    df["width"] = np.array([w for _, _, w in lines], dtype="int8")
    df["toll"] = np.int8(1)
    return df


def test_line_table():
    r = _roads([([(0, 0), (3, 4)], 1, 3), ([(0, 0), (0, 1), (0, 2)], 3, 2)])
    assert r["km"].tolist() == pytest.approx([5, 2], rel=2e-3)
    # 向き（東西が0度）：まん中の線分で測る
    assert r["azimuth"].tolist() == [53, 90]
    # 同じ点は、整数の座標でも同じになる
    assert (r.loc[0, ["x1", "y1"]].tolist()) == (r.loc[1, ["x1", "y1"]].tolist())


def test_mesh_code():
    # 2分の1地域メッシュ（1 南西・2 南東・3 北西・4 北東）の番号と中心
    code = drive_time.mesh500_code(np.array([130.7417, 130.7450]), np.array([32.7898, 32.7860]))
    assert code.tolist() == [493015493, 493015492]
    code = code[:1]
    lon, lat = drive_time.mesh500_center(code)
    assert abs(lon[0] - 130.7417) <= 0.00625 / 2 + 1e-9 and abs(lat[0] - 32.7898) <= 1 / 240 / 2 + 1e-9
    rng = np.random.default_rng(1)
    lo, la = rng.uniform(123, 146, 1000), rng.uniform(24, 45.5, 1000)
    c = drive_time.mesh500_code(lo, la)
    assert (drive_time.mesh500_code(*drive_time.mesh500_center(c)) == c).all()


def test_nearest_hospital_by_road():
    """1本道（国道10km＋細い道2km）と離れ島。病院は左端。時間は、いちばん近い病院からの道のりで決まる。"""
    lines = [([(i, 0), (i + 1, 0)], 1, 3) for i in range(10)]  # 国道 0〜10km
    lines += [([(10, 0), (10, 2)], 3, 1)]  # 幅3m未満の道 2km
    lines += [([(100, 0), (106, 0)], 3, 2)]  # つながらない島の道 6km
    lines += [([(50, 50), (51, 50)], 3, 2)]  # 1km だけの切れ端
    roads = _roads(lines)
    kind = drive_time.road_kinds(roads, None)
    assert kind.tolist() == [4] * 10 + [-1] + [6, 6]
    kmh = np.where(kind < 0, 10.0, np.array([80, 70, 60, 75, 40, 30, 20.0])[np.maximum(kind, 0)])
    net = drive_time.Network(roads, kind)
    assert net.n == 16
    # 載せてよい節点：国道の11点と島の2点（細い道の先と、切れ端は除く）
    assert int(net.usable.sum()) == 13
    g = net.graph(roads["km"].to_numpy() / kmh * 60)
    hosp, dist = net.snap(*[np.array([v]) for v in _pt(0.01, 0.1)])
    assert dist[0] == pytest.approx(0.1, abs=0.01)
    t = drive_time.nearest_minutes(g, hosp)
    at = {(round((x - LON) * KX), round((y - LAT) * KY)): v for x, y, v in zip(net.lon, net.lat, t, strict=True)}
    assert at[(0, 0)] == 0 and at[(10, 0)] == pytest.approx(15, rel=3e-3)  # 10km ÷ 40km/h
    assert at[(10, 2)] == pytest.approx(27, rel=3e-3)  # ＋ 2km ÷ 10km/h
    assert np.isinf(at[(100, 0)]) and np.isinf(at[(50, 50)])
    # 病院を右端にも足すと、まん中がいちばん遠い。1回の探索で、近いほうの病院までの時間になる
    h2, _ = net.snap(*(np.array(v) for v in zip(_pt(0, 0), _pt(10, 0), strict=True)))
    t2 = drive_time.nearest_minutes(g, h2)
    assert np.max(t2[net.usable & np.isfinite(t2)]) == pytest.approx(7.5, rel=5e-3)


def test_expressway_kind():
    """国道のうち、高速道路データの自動車専用道路に沿うものだけを見分ける。"""
    roads = _roads([([(0, 0), (1, 0)], 1, 4), ([(0.5, -0.5), (0.5, 0.5)], 1, 3), ([(0, 0.2), (1, 0.2)], 1, 3), ([(0, 0.01), (1, 0.01)], 4, 4)])
    hw = gpd.GeoDataFrame({"category": [3]}, geometry=[shapely.LineString([_pt(-1, 0.01), _pt(2, 0.01)])], crs=transit.CRS)
    # 沿う国道、交わる国道、200m 離れた国道、高速自動車国道等
    assert drive_time.road_kinds(roads, hw).tolist() == [1, 4, 4, 1]


def test_mesh_shares():
    roads = _roads([([(i * 0.1, 0), (i * 0.1 + 0.1, 0)], 3, 2) for i in range(60)])  # 6km の道
    kind = drive_time.road_kinds(roads, None)
    net = drive_time.Network(roads, kind)
    t = {"a": net.lon * 0 + 29.0, "ab": np.full(net.n, np.inf)}
    codes = np.unique(drive_time.mesh500_code(net.lon, net.lat))
    far = drive_time.mesh500_code(np.array([LON + 1]), np.array([LAT + 1]))
    s = drive_time.mesh_shares(np.r_[codes, far], net, t).set_index("mesh_id")
    assert (s.loc[codes, "basis"] == "道路").all() and s.loc[far[0], "basis"] == "道路なし"
    assert (s.loc[codes, "share_a30"] == 1).all() and (s.loc[codes, "share_ab60"] == 0).all()
    assert s.loc[far[0], "share_a60"] == 0
    # 所要時間が1割長いと 31.9分で、30分に届かない
    assert (s.loc[codes, "share_a30_slow"] == 0).all() and (s.loc[codes, "share_a30_fast"] == 1).all()


def test_split_weights():
    """境界をまたぐメッシュは、町丁字の人口で市区町村に分ける。人のいないメッシュは等分。"""
    mesh = pd.DataFrame({"pref_code": "43", "mesh_id": ["m1", "m2", "m3"], "shicode": ["43101_43102", "43213", "43101_43213"]})
    pieces = pd.DataFrame({"mesh_id": ["m1", "m1", "m1"], "code5": ["43101", "43102", "43102"], "pop": [30.0, 50.0, 20.0]})
    w = drive_time.split_weights(mesh, pieces).set_index(["mesh_id", "code5"])["weight"]
    assert w.loc[("m1", "43101")] == pytest.approx(0.3) and w.loc[("m1", "43102")] == pytest.approx(0.7)
    assert w.loc[("m2", "43213")] == 1 and w.loc[("m3", "43101")] == 0.5


def test_speed_and_location_tables():
    s = drive_time.load_speeds()
    assert len(s) == 48 and s.notna().all().all() and (s > 5).all().all()
    h = drive_time.target_hospitals()
    assert h["target"].isin(["A", "B"]).all() and h["lat"].between(24, 46).all() and h["lon"].between(123, 146).all()


@pytest.fixture(scope="module")
def mod60():
    return runner.load_module("drive_60min_acute_a_pop_share")


def test_indicator_60min(mod60):
    inputs = mod60.load_inputs(sample=True)
    k, notes = mod60.compute(**inputs)
    d = k.set_index("area_code")
    # 宇城市：メッシュの人口 500 + 1500 + 20 = 2020、60分以内 500 + 1500×0.4 = 1100
    assert d.loc["4302", "pop_2025"] == 2020 and d.loc["4302", "pop_within"] == 1100
    assert d.loc["4302", "within_pct"] == round(1100 / 2020 * 100, 1)
    assert d.loc["4302", "within_slow_pct"] == round(800 / 2020 * 100, 1) and d.loc["4302", "within_fast_pct"] == round(1400 / 2020 * 100, 1)
    assert d.loc["4302", "within_a30_pct"] == round(250 / 2020 * 100, 1) and d.loc["4302", "no_road_pct"] == 1.0
    # 65歳以上：200 + 600×0.4 = 440 ÷ 810
    assert d.loc["4302", "within_65_pct"] == round(440 / 810 * 100, 1)
    # 熊本市：メッシュの人口 1500 を国勢調査の 3000 にそろえる（割合は変わらない）
    assert d.loc["4312", "pop_2025"] == 3000 and d.loc["4312", "within_pct"] == 100
    assert any("病院の側から1回の探索でまとめて求めています" in n for n in notes)


def test_indicator_30min_and_units():
    mod = runner.load_module("drive_30min_acute_ab_pop_share")
    inputs = mod.load_inputs(sample=True)
    k, _ = mod.compute(**inputs)
    d = k.set_index("area_code")
    assert d.loc["4302", "pop_within"] == 500 + 750 and "within_a60_pct" in d.columns and "within_ab30_pct" not in d.columns
    # 2040年：300 + 900×0.5 = 750 ÷ 1210
    assert d.loc["4302", "within_2040_pct"] == round(750 / 1210 * 100, 1)
    m, _ = mod.compute(**inputs, unit="municipality")
    assert m["area_code"].tolist() == ["43100", "43213"]
    w, _ = mod.compute(**inputs, unit="municipality", ward_level=True)
    assert w.set_index("area_code")["pop_2025"].to_dict() == {"43101": 2000, "43102": 1000, "43213": 2020}
    p, _ = mod.compute(**inputs, unit="prefecture")
    assert p["pop_within"].tolist() == [3000 + 1250]
