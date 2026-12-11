"""令和2年国勢調査 第18表（利用交通手段）の変換（chiiki_od.commute）と、指標 car_commute_share を合成サンプルで確かめる。"""

from __future__ import annotations

import pytest

from chiiki_od import commute, runner


def _rows():
    """e18.xlsx を小さくまねたもの（9行目が見出し、「地域識別コード」の次の行から本体）。値は（総数, 不詳, 自家用車）。"""
    head = ["地域識別コード", "都道府県", "地域", "利用交通手段", commute.RES, commute.WORK]
    rows = [["第18表"]] + [[""] * 6 for _ in range(7)] + [head, ["地域識別コード", "", "", "", "", ""]]
    areas = [
        ("a", "00_全国", "00000_全国", (350, 15, 140)),
        ("a", "01_北海道", "01000_北海道", (300, 5, 140)),
        ("1", "01_北海道", "01100_札幌市", (300, 5, 140)),
        ("0", "01_北海道", "01101_札幌市中央区", (100, 5, 20)),
        ("0", "01_北海道", "01102_札幌市北区", (200, "-", 120)),
        ("a", "13_東京都", "13000_東京都", (50, 10, 0)),
        ("1", "13_東京都", "13100_特別区部", (50, 10, 0)),
        ("0", "13_東京都", "13101_千代田区", (50, 10, "-")),
    ]
    for flag, pref, area, (total, unknown, car) in areas:
        for m, name in commute.MODES.items():
            v = {"00": total, "10": unknown, "05": car}.get(m, 0)
            rows.append([flag, pref, area, f"{m}_{name}", v, v])
    return rows


def test_parse_rows():
    df, report = commute.parse_rows(_rows())
    d = df.set_index("municipality_code")
    assert d.loc["00000", "level"] == "national" and d.loc["01000", "level"] == "prefecture"
    assert d.loc["01100", "level"] == "designated_city" and d.loc["13100", "level"] == "aggregate"
    assert d.loc["01101", "level"] == "ward" and d.loc["13101", "level"] == "municipality"
    assert d.loc["01102", "res_unknown"] == 0 and d.loc["13101", "res_car"] == 0  # 「-」は0
    assert d.loc["01101", "res_car"] == 20 and d.loc["01101", "work_total"] == 100
    assert all(report["sum_matches_national"].values())


@pytest.mark.parametrize(("flag", "code", "level"), [
    ("a", "00000", "national"), ("a", "43000", "prefecture"), ("1", "43100", "designated_city"),
    ("1", "13100", "aggregate"), ("0", "43101", "ward"), ("0", "43202", "municipality"),
])
def test_level_of(flag, code, level):
    assert commute.level_of(flag, code) == level


def test_car_commute_share_units():
    mod = runner.load_module("car_commute_share")
    inputs = mod.load_inputs(sample=True)
    k, notes = mod.compute(**inputs, unit="koso_kuiki")
    r = k.set_index("area_code")
    # 札幌：自家用車 20,000+50,000 ÷（通勤・通学者 220,000 − 不詳 16,000）
    assert r.loc["0104", "car"] == 70000 and r.loc["0104", "answered"] == 204000
    assert r.loc["0104", "car_share_pct"] == 34.3 and r.loc["0104", "unknown_pct"] == 7.3
    assert r.loc["4310", "unknown_pct"] == 0.0
    assert any(n.startswith("全国：自家用車 202,000人 ÷ 利用交通手段の分かる通勤者・通学者 393,000人") for n in notes)
    m, _ = mod.compute(**inputs, unit="municipality")
    assert m.set_index("area_code").loc["01100", "car_share_pct"] == 34.3  # 区の行を市にまとめる
    p, _ = mod.compute(**inputs, unit="prefecture")
    pr = p.set_index("area_code")
    assert pr.loc["43", "car"] == 132000 and pr.loc["43", "car_share_pct"] == 69.8
    assert p["car"].sum() == k["car"].sum() == 202000
