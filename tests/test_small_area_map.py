"""町丁字の地図（chiiki_od.small_area_map）：つなぎ方・秘匿の扱い・TopoJSON を、合成の境界で確かめる。"""

import json

import numpy as np
import pandas as pd
import pytest

gpd = pytest.importorskip("geopandas")
shapely = pytest.importorskip("shapely")

from chiiki_od import small_area_map as sm  # noqa: E402

M = "43101"


def box(i, j, w=0.01):
    x, y = 130.70 + i * w, 32.80 + j * w
    return shapely.box(x, y, x + w, y + w)


def r2(rows):
    """(KEY_CODE, S_NAME, 列, 行) の並びから、令和2年の境界の GeoDataFrame を作る。"""
    return gpd.GeoDataFrame(
        {"KEY_CODE": [r[0] for r in rows], "S_NAME": [r[1] for r in rows], "CITY_NAME": "熊本市中央区",
         "code5": [r[0][:5] for r in rows], "JINKO": 10},
        geometry=[box(r[2], r[3]) for r in rows], crs=sm.CRS)


def r7(rows):
    """(町丁字コード, レベル, 大字名, 字・丁目名, 人口, 65歳以上, 一人暮らし, 秘匿, 秘匿先) の並びから、read_r7 と同じ形の表を作る。"""
    recs = []
    for sa, lv, oaza, aza, pop, p65, single, sec, to in rows:
        rec = {"key_code": M + sa, "pref_code": "43", "municipality_code": M, "small_area_code": sa, "level": lv,
               "secret": sec, "secret_to": to, "pref_name": "熊本県", "city_group_name": "熊本市", "municipality_name": "熊本市中央区",
               "oaza_name": oaza, "aza_name": aza}
        for c in sm.COUNT_COLS:
            rec[c] = np.nan if sec == "秘匿地域" else 0
        if sec != "秘匿地域":
            rec.update(pop_total=pop, pop_65plus=p65, elderly_single=single, households=pop // 2, age_unknown=0)
        recs.append(rec)
    df = pd.DataFrame(recs)
    df["key9"] = df["key_code"].str[:9]
    aza = df["aza_name"].fillna("-")
    df["area_name"] = np.where(df["level"].eq(4) & aza.ne("-"), df["oaza_name"].fillna("") + aza, df["oaza_name"].fillna(""))
    return df


@pytest.fixture
def case():
    g = r2([
        ("43101001001", "出水一丁目", 0, 0), ("43101001002", "出水二丁目", 1, 0),   # 1. コード（丁目まで同じ）
        ("43101002001", "本町一丁目", 2, 0), ("43101002002", "本町二丁目", 3, 0),   # 2. 大字のコード（令和7年は丁目が3つ）
        ("431010030", "旧町", 4, 0),                                            # 3. 名前（令和7年はコード 0090）
        ("431010040", "大字和田", 0, 1),                                        # 4. 令和7年の地区をまとめる（和田 0130 が分かれた）
        ("43101005001", "山田一丁目", 1, 1),                                     # 二重に数えない：山田は 0060 で町丁字ごとにつながる
        ("43101006001", "山田一丁目", 2, 1),
        ("431010070", "消えた町", 3, 1),                                         # 令和7年とつながらない
    ])
    t = r7([
        ("", 1, None, None, 1000, 300, 60, None, None),
        ("0010", 3, "出水", "-", 300, 90, 20, None, None),
        ("001001", 4, "出水", "一丁目", 300, 90, 20, "合算地域あり", None),
        ("001002", 4, "出水", "二丁目", 0, 0, 0, "秘匿地域", "001001"),   # 秘匿：値は一丁目に含まれる
        ("0020", 3, "本町", "-", 200, 60, 12, None, None),
        ("002001", 4, "本町", "一丁目", 100, 30, 6, None, None),
        ("002002", 4, "本町", "二丁目", 50, 15, 3, None, None),
        ("002003", 4, "本町", "三丁目", 50, 15, 3, None, None),
        ("0040", 2, "大字和田", None, 10, 5, 1, None, None),
        ("0060", 3, "山田", "-", 100, 30, 6, None, None),
        ("006001", 4, "山田", "一丁目", 100, 30, 6, None, None),
        ("0090", 2, "旧町", None, 80, 40, 8, None, None),
        ("0130", 2, "和田", None, 290, 50, 10, None, None),
        ("0200", 2, "新しい町", None, 20, 5, 0, None, None),
    ])
    return g, t


def test_norm():
    assert sm.norm("大字和田") == "和田"
    assert sm.norm("一四区") == sm.norm("十四区") == "14区"
    assert sm.norm("百二十番") == "120番"
    assert sm.norm("町丁字コード0030の計") == ""
    assert sm.norm("緑ヶ丘") == "緑ケ丘"
    assert sm.consistent("出水一丁目", "出水") and sm.consistent("", "x") and not sm.consistent("正津川", "大畑町")


def test_match(case):
    g, t = case
    unit, method, um = sm.match(g, t)
    u = dict(zip(g["KEY_CODE"], unit, strict=True))
    assert u["43101001001"] == "43101001001" and method["43101001001"] == "コード"
    assert u["43101002001"] == u["43101002002"] == "431010020" and method["431010020"] == "大字のコード"
    assert u["431010030"] == "431010090" and method["431010090"] == "名前"
    assert u["431010040"] == "431010040+431010130" and method[u["431010040"]] == "名前（令和7年の地区をまとめた）"
    # 山田は 0060 で町丁字ごとにつながったので、古いコード 0050 の地物には当てない（大字の計と町丁字を二重に数えない）
    assert u["43101006001"] == "43101006001" and pd.isna(u["43101005001"])
    assert pd.isna(u["431010070"])
    assert list(um["key9"]) == ["431010200"]


def test_build_units(case):
    g, t = case
    unit, method, _ = sm.match(g, t)
    units = sm.build_units(g, unit, method, t).set_index("code")
    # 秘匿の二丁目の形は一丁目の地物に足される（値は一丁目のもの）
    assert "43101001002" not in units.index
    one = units.loc["43101001001"]
    assert one["merged_secret"] == "43101001002" and one["pop_total"] == 300
    assert one.geometry.area == pytest.approx(box(0, 0).area * 2)
    # まとめた地物は合計
    wada = units.loc["431010040+431010130"]
    assert wada["pop_total"] == 300 and wada["unit_level"] == "複数の地区をまとめた"
    assert wada["alone_pct"] == round(11 / 55 * 100, 1)
    assert units.loc["431010020", "unit_level"] == "大字"
    assert units.loc["R2:431010070", "unit_level"] == "令和7年の値なし" and pd.isna(units.loc["R2:431010070", "pop_total"])
    assert units.loc["43101006001", "aging_rate"] == 30.0
    # 地図の値の合計は、つながらなかった地区（0200）と、値のない古い地物を除いて令和7年の市区町村の値に一致
    summ = sm.summary(units.reset_index(), t)
    assert summ["pop_total_on_map"].iat[0] == 980  # 0200（新しい町）の20人だけ載らない


def test_topology_shares_edges_and_roundtrips():
    geoms = [box(0, 0), box(1, 0), box(0, 1).union(box(2, 2))]  # 3つ目は離れた島を持つ
    topo = sm.topology(geoms, ["a", "b", "c"], ["m1", "m1", "m2"])
    # 隣どうしの辺（a と b の間）は1本の弧として共有される
    arcs = topo["arcs"]
    used = {}
    for gi, gm in enumerate(topo["objects"]["areas"]["geometries"]):
        polys = [gm["arcs"]] if gm["type"] == "Polygon" else gm["arcs"]
        for rings in polys:
            for ring in rings:
                for i in ring:
                    used.setdefault(i if i >= 0 else ~i, set()).add(gi)
    assert any(us == {0, 1} for us in used.values())
    # 市区町村の線：m1 と m2 の境と外周だけ（a と b の間の弧は入らない）
    lines = {a[0] for a in topo["objects"]["municipality_lines"]["arcs"]}
    shared_ab = [i for i, us in used.items() if us == {0, 1}]
    assert shared_ab and not set(shared_ab) & lines
    assert {i for i, us in used.items() if us == {0, 2}} <= lines

    # 戻して面積を比べる
    (sx, sy), (tx, ty) = topo["transform"]["scale"], topo["transform"]["translate"]
    dec = []
    for a in arcs:
        x = y = 0
        pts = []
        for dx, dy in a:
            x += dx
            y += dy
            pts.append((x * sx + tx, y * sy + ty))
        dec.append(pts)

    def ring(ids):
        pts = []
        for i in ids:
            a = dec[i] if i >= 0 else dec[~i][::-1]
            pts.extend(a if not pts else a[1:])
        return shapely.Polygon(pts)

    for gm, orig in zip(topo["objects"]["areas"]["geometries"], geoms, strict=True):
        polys = [gm["arcs"]] if gm["type"] == "Polygon" else gm["arcs"]
        area = sum(ring(rings[0]).area for rings in polys)
        assert area == pytest.approx(orig.area, rel=1e-3)
        assert gm["id"] in ("a", "b", "c")
    json.dumps(topo)


def test_site_files_and_check(case, tmp_path, monkeypatch):
    g, t = case
    unit, method, _ = sm.match(g, t)
    units = sm.build_units(g, unit, method, t)
    monkeypatch.setattr(sm.paths, "SITE", tmp_path)
    info = sm.site_files(units, "43", tmp_path / sm.SITE_DIR)
    topo = json.loads((tmp_path / info["topo"]).read_text(encoding="utf-8"))
    ids = [gm["id"] for gm in topo["objects"]["areas"]["geometries"]]
    csv = pd.read_csv(tmp_path / info["csv"], dtype={"code": str, "municipality_code": str})
    assert ids == list(csv["code"]) and list(csv.columns) == sm.SITE_COLUMNS
    (tmp_path / sm.SITE_DIR / "index.json").write_text(json.dumps({"prefectures": {"43": info, "44": {"topo": "small_area/44.topo.json"}}}), encoding="utf-8")
    errs = sm.check()
    assert errs == ["site/small_area/44.topo.json（44）がありません"]


def test_denominator_zero():
    u = pd.DataFrame({"pop_total": [0, 10, np.nan, 0, 5], "age_unknown": [0, 0, np.nan, 0, 0], "pop_65plus": [0, 0, np.nan, 0, 2],
                      "unit_level": ["町丁字", "町丁字", "秘匿", "令和7年の値なし", "大字"]})
    # 高齢化率の分母は年齢「不詳」を除く人口、一人暮らしの割合の分母は65歳以上人口
    assert sm.denominator_zero(u, "aging_rate").tolist() == [True, False, False, False, False]
    assert sm.denominator_zero(u, "alone_pct").tolist() == [True, True, False, False, False]


def test_water_polygons_are_used_for_matching_but_not_drawn():
    """水面（HCODE 8154）の地物：つなぎ方には使うが、地図の形からは除く（舞鶴湾が四所白杉の色で塗られた不具合）。"""
    g = r2([
        ("431010010", "陸の町", 0, 0),
        ("431010020", "水面", 1, 0),          # 秘匿の水面：値は「陸の町」に合算されている
        ("431010030", "港町", 2, 0), ("431010030", "港町", 3, 0),  # 陸と水面の両方を持つ地区（同じコードの2つの地物）
        ("431010040", "水面調査区", 4, 0),    # 人のいない水面だけの地区
    ])
    g["water"] = [False, True, False, True, True]
    t = r7([
        ("", 1, None, None, 150, 45, 9, None, None),
        ("0010", 2, "陸の町", None, 100, 30, 6, "合算地域あり", None),
        ("0020", 2, "水面", None, 0, 0, 0, "秘匿地域", "0010"),
        ("0030", 2, "港町", None, 50, 15, 3, None, None),
        ("0040", 2, "水面調査区", None, 0, 0, 0, None, None),
    ])
    unit, method, _ = sm.match(g, t)
    units = sm.build_units(g, unit, method, t).set_index("code")
    # 秘匿の水面は陸の町に合算されるが、形は陸の町だけ（水面の分を足さない）
    land = units.loc["431010010"]
    assert land["merged_secret"] == "431010020" and land["pop_total"] == 100
    assert land.geometry.area == pytest.approx(box(0, 0).area)
    # 陸と水面を持つ地区は、陸の部分だけ
    assert units.loc["431010030"].geometry.area == pytest.approx(box(2, 0).area)
    # 水面だけの地区は「水面」で、地図には載らない（サイトの CSV・TopoJSON にも出ない）
    assert units.loc["431010040", "unit_level"] == "水面"
    assert "431010040" not in set(sm.on_map(units.reset_index())["code"])
    summ = sm.summary(units.reset_index(), t)
    assert summ["pop_total_on_map"].iat[0] == 150
