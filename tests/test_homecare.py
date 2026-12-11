"""在宅医療にかかる地域別データ集（chiiki_od.homecare）と、政令市の値を区に配る処理（chiiki_od.areas）、
在宅医療の5指標を、合成サンプルで確かめる。"""

from __future__ import annotations

import pandas as pd
import pytest

from chiiki_od import areas, homecare, inputs, runner

# ---- 政令市の値を区に配る ---------------------------------------------------------

@pytest.mark.parametrize(("total", "shares", "expected"), [
    (10, [1 / 3, 1 / 3, 1 / 3], [4, 3, 3]),         # 余りは剰余の大きい順（同じなら先の区）
    (7, [0.5, 0.25, 0.25], [3, 2, 2]),
    (0, [0.6, 0.4], [0, 0]),
])
def test_largest_remainder_keeps_total(total, shares, expected):
    got = areas._largest_remainder(total, pd.Series(shares))
    assert got == expected and sum(got) == total


def test_largest_remainder_non_integer_and_missing():
    assert areas._largest_remainder(2.5, pd.Series([0.5, 0.5])) == pytest.approx([1.25, 1.25])
    assert all(pd.isna(x) for x in areas._largest_remainder(pd.NA, pd.Series([0.5, 0.5])))


def test_split_cities_to_wards():
    pop = inputs.population("population_jumin_r6", sample=True)
    c = pd.DataFrame({"code5": ["01100", "43100", "43202"], "n": [6000, 3600, 1800]})
    out, notes = areas.split_cities_to_wards(c, pop, ["n"], "pop_75plus")
    got = out.set_index("code5")["n"].to_dict()
    # 札幌市は区の75歳以上人口 1,800・2,200、熊本市は 900・700 の割合で配る
    assert got == {"43202": 1800, "01101": 2700, "01102": 3300, "43101": 2025, "43103": 1575}
    assert out["n"].sum() == c["n"].sum()
    assert notes == ["政令市 2 市の値を、区の pop_75plus の割合で区に配った"]


def test_split_keeps_city_without_ward_population():
    pop = inputs.population("population_jumin_r6", sample=True)
    c = pd.DataFrame({"code5": ["14130"], "n": [100]})  # 川崎市（サンプルの人口に区がない）
    out, notes = areas.split_cities_to_wards(c, pop, ["n"], "pop_75plus")
    assert out["code5"].tolist() == ["14130"] and out["n"].tolist() == [100]
    assert "区の人口が分からない政令市 1 市（14130）" in notes[0]


# ---- 変換 ---------------------------------------------------------------------

def _sheet(national_i14=30):
    """データ集の1年のシートを小さくまねたもの（見出しの行の位置は本物と違う）。"""
    return [
        ["在宅医療にかかる地域別データ集"],
        ["", "", "", "", "", "（項目番号）", "", 13, 14, 66],
        ["", "", "", "", "", "時点", "", 45200, "R5.9月間", "R5.1～R5.12"],
        ["", "都道府県コード", "二次医療圏コード", "市区町村コード", "都道府県", "市区町村", "区分", "（施設)", "（件）", "（％）"],
        ["", "", "", "", "（全国計）", "", "", 3, national_i14, 10.0],
        ["", 1, 104, 1100, "北海道", "札幌市", "市", 2, 20, 5.0],
        ["", 43, 4308, 43202, "熊本県", "八代市", "市", 1, 10, "‐"],
    ]


def test_parse_sheet():
    df, meta = homecare.parse_sheet(_sheet(), "r5")
    assert df["municipality_code"].tolist() == ["01100", "43202"]
    assert df["secondary_area_code"].tolist() == ["0104", "4308"]
    assert df["i14"].tolist() == [20.0, 10.0]
    assert pd.isna(df.loc[1, "i66"])  # 記号「‐」は欠損
    m = meta.set_index("column")
    assert m.loc["i13", "as_of"] == "2023-10-01" and m.loc["i14", "as_of"] == "R5.9月間"
    assert bool(m.loc["i13", "sum_matches_total"]) and bool(m.loc["i14", "sum_matches_total"])
    assert pd.isna(m.loc["i66", "sum_matches_total"])  # 割合は足し上げない


def test_parse_sheet_flags_total_mismatch():
    _, meta = homecare.parse_sheet(_sheet(national_i14=31), "r5")
    assert meta.set_index("column").loc["i14", "sum_matches_total"] == False  # noqa: E712


def test_item_names_prefix_parent():
    rows = [["", 13, "訪問診療　病院　施設数"], ["", 14, "訪問診療　病院　実施件数"],
            ["", 16, "うち、在宅療養支援病院　実施件数"], ["", "", "注記"]]
    assert homecare.item_names(rows) == {13: "訪問診療 病院 施設数", 14: "訪問診療 病院 実施件数",
                                         16: "訪問診療 病院 うち、在宅療養支援病院 実施件数"}


# ---- 指標 ---------------------------------------------------------------------

def _run(cid, unit):
    mod = runner.load_module(cid)
    return mod.compute(**mod.load_inputs(sample=True), unit=unit)


def test_home_visits_units():
    res, notes = _run("home_visits_per_100k_75plus", "koso_kuiki")
    r = res.set_index("area_code")
    # 札幌市の 6,000件は区に配ってから札幌の構想区域へ。人口は区の行の合計（4,000）
    assert r.loc["0104", "home_visits"] == 6000 and r.loc["0104", "pop_75plus"] == 4000
    assert r.loc["0104", "home_visits_per_100k_75plus"] == 150000.0
    assert r.loc["4312", "home_visits"] == 3600  # 熊本市の区はどれも熊本・上益城
    assert res["home_visits"].sum() == 12300
    assert (res["home_visits_hospital"] + res["home_visits_clinic"] == res["home_visits"]).all()
    assert r.loc["0104", "support_share_pct"] == pytest.approx(88.3)
    assert any("区の75歳以上人口の割合で区に配って" in n for n in notes)
    m, mnotes = _run("home_visits_per_100k_75plus", "municipality")
    assert m.set_index("area_code").loc["01100", "home_visits"] == 6000  # 市区町村の単位では市に戻る
    assert not any("区の75歳以上人口の割合で区に配って" in n for n in mnotes)
    p, _ = _run("home_visits_per_100k_75plus", "prefecture")
    assert p["home_visits"].sum() == 12300


@pytest.mark.parametrize("cid", ["house_calls_per_100k_75plus", "home_end_of_life_care_per_100k_75plus",
                                 "home_dental_visits_per_100k_75plus"])
def test_other_counts_keep_total(cid):
    mod = runner.load_module(cid)
    data = mod.load_inputs(sample=True)["data"]
    num = list(mod.SPEC)[0]
    expected = homecare.counts(data, mod.YEAR, mod.SPEC)[num].sum()
    for unit in ["koso_kuiki", "municipality", "prefecture"]:
        res, _ = _run(cid, unit)
        assert res[num].sum() == expected


def test_home_pharmacies_uses_r6_and_total_population():
    res, notes = _run("home_pharmacies_per_100k_75plus", "koso_kuiki")
    r = res.set_index("area_code")
    assert r.loc["0104", "home_pharmacies"] == 150 and r.loc["0104", "pharmacies"] == 200
    assert r.loc["0104", "pharmacies_per_100k"] == pytest.approx(200 / 35000 * 1e5, abs=0.05)
    assert r.loc["0104", "home_share_pct"] == 75.0
    assert res["home_pharmacies"].sum() == 307
    assert notes[-1] == "データ集の市区町村の合計：居宅等で調剤できる薬局 307、薬局 410"


def test_old_code_is_mapped():
    data = homecare.load(sample=True).copy()
    data.loc[data["municipality_code"] == "43203", "municipality_code"] = "40305"  # 那珂川町の旧コードに見立てる
    c = homecare.counts(data, "r5", {"n": ["i14"]})
    new, notes = areas.to_current(c["code5"])
    assert "40231" in set(new) and "40305" not in set(new)
    assert any("40305" in n for n in notes)


# ---- 古い年のシートと推移 -------------------------------------------------------

@pytest.mark.parametrize(("value", "year", "expected"), [
    (45200, "r5", "2023-10-01"),
    ("R5.9月間", "r5", "R5.9月間"),
    ("R29月間", "r2", "R2.9月間"),     # 元のファイルで点が抜けている
    ("29.10.1", "h29", "2017-10-01"),  # 平成のシートは元号がない
    ("299月間", "h29", "H29.9月間"),
    ("26.1～26.12", "h26", "H26.1～26.12"),
])
def test_as_of(value, year, expected):
    assert homecare._as_of(value, year) == expected


def test_parse_sheet_with_misspelled_header():
    rows = _sheet()
    rows[3][1] = "都道府県コ０ド"  # 令和2年のシートの誤記
    df, meta = homecare.parse_sheet(rows, "r2")
    assert len(df) == 2 and bool(meta.set_index("column").loc["i14", "sum_matches_total"])


def test_municipality_population_maps_old_codes():
    pop = pd.DataFrame({
        "municipality_code": ["04423", "22130", "22131", "22132", "22137"],
        "municipality_name": ["黒川郡富谷町", "浜松市", "浜松市中区", "浜松市東区", "浜松市天竜区"],
        "sex": "total", "level": ["municipality", "designated_city", "ward", "ward", "ward"],
        "pop_75plus": [100, 60, 30, 20, 10],
    })
    p, notes = areas.municipality_population(pop, "pop_75plus")
    assert p.set_index("code5").loc["04216", ["municipality_name", "pop_75plus"]].tolist() == ["富谷市", 100]
    assert any("04423" in n for n in notes)
    w, _ = areas.municipality_population(pop, "pop_75plus", ward_level=True)
    # 浜松市の旧区は新区にまとめる（中区・東区 → 中央区、天竜区 → 天竜区）
    assert w.set_index("code5").loc[["22138", "22140"], "pop_75plus"].tolist() == [50, 10]


@pytest.mark.parametrize("cid", ["home_visits_per_100k_75plus_trend", "house_calls_per_100k_75plus_trend",
                                 "home_end_of_life_care_per_100k_75plus_trend",
                                 "home_dental_visits_per_100k_75plus_trend"])
def test_trend_keeps_totals_per_time(cid):
    mod = runner.load_module(cid)
    inputs_ = mod.load_inputs(sample=True)
    num = list(mod.SPEC)[0]
    for unit in ["koso_kuiki", "municipality", "prefecture"]:
        res, _ = mod.compute(**inputs_, unit=unit)
        assert list(res["survey_month"].unique()) == list(homecare.TREND_YEARS.values())
        for y, label in homecare.TREND_YEARS.items():
            expected = homecare.counts(inputs_["data"], y, mod.SPEC)[num].sum()
            assert res.loc[res["survey_month"] == label, num].sum() == expected
        assert (res.groupby("area_code")["area_name"].nunique() == 1).all()


def test_trend_uses_population_of_each_time():
    mod = runner.load_module("home_visits_per_100k_75plus_trend")
    res, notes = mod.compute(**mod.load_inputs(sample=True), unit="koso_kuiki")
    s = res[res["area_code"] == "0104"].set_index("survey_month")
    # 合成サンプルの人口は、前の時点ほど3%ずつ少ない（2023年の札幌の区の75歳以上人口 4,000）
    assert s["pop_75plus"].tolist() == [3640, 3760, 3880, 4000]
    assert s.loc["2014年9月", "home_visits"] == 3000 and s.loc["2023年9月", "home_visits"] == 6000
    assert s.loc["2014年9月", "home_visits_per_100k_75plus"] == pytest.approx(3000 / 3640 * 1e5, abs=0.05)
    assert any(n.startswith("2014年9月：全体") for n in notes)
    assert any("時点ごとの区の75歳以上人口" in n for n in notes)


def test_ltc_facility_capacity():
    mod = runner.load_module("ltc_facility_capacity_per_100k_75plus")
    res, notes = mod.compute(**mod.load_inputs(sample=True), unit="koso_kuiki")
    r = res.set_index("area_code")
    # 札幌市（令和6年）の定員 300＋600＋40 を区に配り、札幌の構想区域へ。人口は区の行の合計（4,000）
    assert r.loc["0104", ["capacity", "capacity_roken", "capacity_tokuyo", "capacity_iryoin"]].tolist() == [940, 300, 600, 40]
    assert r.loc["0104", "capacity_per_100k_75plus"] == 23500.0
    assert r.loc["0104", "capacity_iryoin_per_100k_75plus"] == 1000.0
    assert r.loc["4308", "capacity_iryoin_per_100k_75plus"] == 0.0
    assert res["capacity"].sum() == 1810
    assert any("区の75歳以上人口の割合で区に配って" in n for n in notes)
    p, _ = mod.compute(**mod.load_inputs(sample=True), unit="prefecture")
    assert p["capacity"].sum() == 1810
