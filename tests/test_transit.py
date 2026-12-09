"""駅・バス停の近接人口（chiiki_od.transit と near_transit_pop_share）を、合成の形とサンプルで確かめる。"""

import numpy as np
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
