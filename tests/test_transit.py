"""駅・バス停の近接人口（chiiki_od.transit と near_transit_pop_share）を、合成の形とサンプルで確かめる。"""

import numpy as np
import pandas as pd
import pytest

from chiiki_od import runner

gpd = pytest.importorskip("geopandas")
shapely = pytest.importorskip("shapely")

from chiiki_od import transit  # noqa: E402


def _square(cx, cy, h):
    return shapely.box(cx - h, cy - h, cx + h, cy + h)


def test_coverage_areas():
    crs = transit.local_crs(130.7)
    p = gpd.GeoSeries([shapely.Point(130.7, 32.8)], crs=transit.CRS).to_crs(crs).iloc[0]
    x, y = p.x, p.y
    polys = gpd.GeoDataFrame(geometry=[_square(x, y, 100), _square(x + 2000, y, 100), _square(x, y, 500), _square(x + 3000, y, 100)],
                             crs=crs).to_crs(transit.CRS)
    stops = gpd.GeoDataFrame(geometry=[shapely.Point(130.7, 32.8)], crs=transit.CRS)
    line = shapely.LineString([(x + 3000, y - 50), (x + 3000, y + 50)])  # 駅（ホームの線）
    stations = gpd.GeoDataFrame(geometry=gpd.GeoSeries([line], crs=crs).to_crs(transit.CRS), crs=transit.CRS)
    r = transit.coverage(polys, stations, stops)
    assert r["area"].round(0).tolist() == [40000, 40000, 1000000, 40000]
    # 200m 四方はバス停の300m の円にすべて入る。2km 先は入らない
    assert r.loc[0, "area_bus"] == pytest.approx(40000, rel=1e-6) and r.loc[1, "area_any"] == 0
    # 1km 四方の中の 300m の円（多角形で近似するので、円の面積との差は0.1％未満）
    assert r.loc[2, "area_bus"] == pytest.approx(np.pi * 300**2, rel=1e-3)
    # 駅の線から 800m：200m 四方はすべて入る。どちらかの範囲は、駅とバス停の範囲を重ねたもの
    assert r.loc[3, "area_rail"] == pytest.approx(40000, rel=1e-6) and r.loc[3, "area_bus"] == 0
    assert (r["area_any"] >= r[["area_rail", "area_bus"]].max(axis=1) - 1e-6).all()
    assert (r["area_any"] <= r["area"] + 1e-6).all()


def test_overlapping_stops_are_not_counted_twice():
    crs = transit.local_crs(130.7)
    p = gpd.GeoSeries([shapely.Point(130.7, 32.8)], crs=transit.CRS).to_crs(crs).iloc[0]
    polys = gpd.GeoDataFrame(geometry=[_square(p.x, p.y, 1000)], crs=crs).to_crs(transit.CRS)
    # 同じ場所に事業者ごとの停留所が2つ
    stops = gpd.GeoDataFrame(geometry=[shapely.Point(130.7, 32.8)] * 2, crs=transit.CRS)
    r = transit.coverage(polys, stops.iloc[:0], stops)
    assert r.loc[0, "area_bus"] == pytest.approx(np.pi * 300**2, rel=1e-3)


@pytest.fixture(scope="module")
def mod():
    return runner.load_module("near_transit_pop_share")


def test_municipality(mod):
    res, notes = mod.compute(**mod.load_inputs(sample=True))
    d = res.set_index("area_code")
    assert list(d.index) == ["43100", "43213"]
    # 熊本市：1000×1.0 + 500×0.5 + 100×0.8 + 800×0.25 + 200×0.5 = 1630、人口 2600
    assert d.loc["43100", "pop_near_transit"] == 1630 and d.loc["43100", "pop_total"] == 2600
    assert d.loc["43100", "near_transit_pct"] == round(1630 / 2600 * 100, 1)
    # 65歳以上：300 + 100 + 40 + 100 + 10 = 550 ÷ 970
    assert d.loc["43100", "pop65_near_transit"] == 550 and d.loc["43100", "pop_65plus"] == 970
    # 駅だけ：500 + 30 = 530、面積や市区町村の割合を当てた人口：100 + 200
    assert d.loc["43100", "near_rail_pct"] == round(530 / 2600 * 100, 1)
    assert d.loc["43100", "fallback_pct"] == round(300 / 2600 * 100, 1)
    assert d.loc["43213", "pop_near_transit"] == 60 and d.loc["43213", "near_transit_pct"] == 6.0
    assert any("基本単位区" in n for n in notes)


def test_units(mod):
    inputs = mod.load_inputs(sample=True)
    w, _ = mod.compute(**inputs, ward_level=True)
    assert w.set_index("area_code")["pop_near_transit"].to_dict() == {"43101": 1330, "43102": 300, "43213": 60}
    p, _ = mod.compute(**inputs, unit="prefecture")
    assert p["pop_near_transit"].tolist() == [1690] and p["pop_total"].tolist() == [3600]
    k, _ = mod.compute(**inputs, unit="koso_kuiki")
    assert k.set_index("area_code")["pop_near_transit"].to_dict() == {"4302": 60, "4312": 1630}


def test_small_area(mod):
    res, _ = mod.compute(**mod.load_inputs(sample=True), small_area=True)
    assert len(res) == 7
    assert res.set_index("code").loc["431010030", "near_transit_pct"] == 50.0


def test_mesh_pieces_split_population_by_area():
    """基本単位区の人口を、メッシュとの交わりの面積で分ける。範囲に住む人口は片ごとに数える。"""
    crs = transit.local_crs(130.7)
    p = gpd.GeoSeries([shapely.Point(130.7, 32.8)], crs=transit.CRS).to_crs(crs).iloc[0]
    x, y = p.x, p.y
    # 基本単位区：横に長い 2km × 200m（人口100）と、遠くの 200m 四方（人口50、別の市区町村）
    kb = gpd.GeoDataFrame({"key_code": ["a", "b"], "code5": ["43100", "43200"], "pop_2020": [100.0, 50.0]},
                          geometry=[shapely.box(x - 1000, y - 100, x + 1000, y + 100), _square(x + 5000, y, 100)],
                          crs=crs).to_crs(transit.CRS)
    # メッシュ：左半分・右半分（1km 四方）と、遠くの1つ
    cells = gpd.GeoDataFrame({"mesh_id": ["m1", "m2", "m3"]},
                             geometry=[shapely.box(x - 1000, y - 500, x, y + 500), shapely.box(x, y - 500, x + 1000, y + 500),
                                       shapely.box(x + 4500, y - 500, x + 5500, y + 500)], crs=crs).to_crs(transit.CRS)
    # バス停：左端（x−1000）。300m の円は左のメッシュの片の一部だけ
    stops = gpd.GeoDataFrame(geometry=gpd.GeoSeries([shapely.Point(x - 1000, y)], crs=crs).to_crs(transit.CRS), crs=transit.CRS)
    stations = gpd.GeoDataFrame(geometry=[], crs=transit.CRS)
    ext = gpd.GeoDataFrame(geometry=list(kb.geometry) + list(cells.geometry), crs=transit.CRS)
    crs_m, parts = transit.zones(ext, stations, stops)
    pieces, by_cell = transit.mesh_pieces(kb, cells, crs_m, parts)
    by_muni = transit.by_mesh_muni(pieces)
    assert by_muni.loc[("m1", "43100"), "pop_2020"] == pytest.approx(50, rel=1e-4)
    assert by_muni.loc[("m2", "43100"), "pop_2020"] == pytest.approx(50, rel=1e-4)
    assert by_muni.loc[("m3", "43200"), "pop_2020"] == pytest.approx(50, rel=1e-4)
    assert by_muni["pop_2020"].sum() == pytest.approx(150, rel=1e-6)
    # 左の片（1km × 200m）のうち円に入る面積は、半円を幅200m で切った部分
    assert 0 < by_muni.loc[("m1", "43100"), "pop_any"] < 50
    assert by_muni.loc[("m2", "43100"), "pop_any"] == 0 and by_muni.loc[("m3", "43200"), "pop_any"] == 0
    # メッシュそのものの面積と範囲に入る面積（基本単位区のない所に使う）
    assert by_cell.loc["m1", "area"] == pytest.approx(1e6, rel=1e-3)
    assert by_cell.loc["m1", "area_bus"] == pytest.approx(np.pi * 300**2 / 2, rel=1e-3)
    # メッシュの人口に合わせる：m1 の人口を 80 にすると、m1 の片は 50→80、行のない m2 の片は0
    fit = transit.fit_pieces(pieces, pd.DataFrame({"mesh_id": ["m1", "m3"], "code5": ["43100", "43200"], "pop_2020": [80.0, 50.0]}))
    by_kb = fit.groupby("kb")["pop_2020"].sum()
    assert by_kb.loc[0] == pytest.approx(80, rel=1e-6) and by_kb.loc[1] == pytest.approx(50, rel=1e-6)
    assert fit.groupby("kb")["pop_any"].sum().loc[0] == pytest.approx(by_muni.loc[("m1", "43100"), "pop_any"] * 80 / 50, rel=1e-6)


@pytest.fixture(scope="module")
def mod2040():
    return runner.load_module("near_transit_pop_share_2040")


def test_2040_shares_and_scaling(mod2040):
    inputs = mod2040.load_inputs(sample=True)
    w, notes = mod2040.compute(**inputs, ward_level=True)
    d = w.set_index("area_code")
    # 熊本市中央区：範囲に住む 1400×0.7 + 450×0.4 = 1160、人口 1850 → 62.7％。人口は社人研の推計（5400）にそろえる
    assert d.loc["43101", "near_transit_2040_pct"] == round(1160 / 1850 * 100, 1)
    assert d.loc["43101", "pop_2040"] == 5400 and d.loc["43101", "pop65_2040"] == 2286
    assert d.loc["43101", "pop_near_transit_2040"] == round(1160 * 5400 / 1850)
    # 65歳以上：450×0.7 + 150×0.4 = 375 ÷ 600。2020年は同じ割合を2020年の人口に：1500×0.7 + 500×0.4 = 1250 ÷ 2000
    assert d.loc["43101", "near_transit_65_2040_pct"] == 62.5
    assert d.loc["43101", "near_transit_2020_pct"] == 62.5 and d.loc["43101", "change_2020_2040_pt"] == 0.2
    # 八代市：面積の割合を当てたメッシュの人口 120 ÷ 300
    assert d.loc["43202", "near_transit_2040_pct"] == 22.0 and d.loc["43202", "fallback_pct"] == 40.0
    assert any("2040年の推計人口の指標" in n for n in notes)


def test_2040_units(mod2040):
    inputs = mod2040.load_inputs(sample=True)
    m, _ = mod2040.compute(**inputs)
    assert "43100" in set(m["area_code"]) and "43101" not in set(m["area_code"])
    pop = mod2040.load_inputs(sample=True)
    p, _ = mod2040.compute(**pop, unit="prefecture")
    d = p.set_index("area_code")
    assert d.loc["43", "pop_2040"] == 5400 + 4500 + 8994 + 4502
    # 都道府県の割合は、市区町村ごとにそろえた人口で重みを付けて足したもの
    m2, _ = mod2040.municipal(**pop)
    k = m2[m2["code5"].str.startswith("43")]
    assert d.loc["43", "near_transit_2040_pct"] == round(k["near_2040"].sum() / k["pop_2040"].sum() * 100, 1)
