"""人口の指標（85歳以上人口の割合、2040年の推計人口と増減）と、推計人口の浜通り地域の按分（chiiki_od.projection）。

合成サンプル：tests/fixtures/population_jumin_sample.csv（85歳以上の5歳階級の列）、ipss_projection_sample.csv（男女別、2025・2040年）。
浜通り地域の按分は、このファイルの中で作る小さな表で確かめる。
"""

import pandas as pd
import pytest

from chiiki_od import compare, demand, projection, runner


def _run(card_id, **options):
    mod = runner.load_module(card_id)
    res, notes = mod.compute(**mod.load_inputs(sample=True), **options)
    return res.set_index("area_code"), notes


# ---- 85歳以上人口の割合 -------------------------------------------------------------------------

def test_pop_85plus_share_municipality():
    d, _ = _run("pop_85plus_share")
    assert list(d.index) == ["01100", "43100", "43202", "43203"]  # 人口0の色丹村は除く
    # 85歳以上人口は区・市町村の行を足し、人口は市の合計行（ほかの指標と同じ。実データでは区の合計と市の行は一致する）
    assert d.loc["01100", ["pop_85plus", "pop_total"]].tolist() == [1400, 50000]
    assert d.loc["01100", "share_85plus"] == pytest.approx(2.8)
    # 熊本市は市の合計行がないので区を足し上げる：(250 + 170) ÷ (6000 + 5000)
    assert d.loc["43100", ["pop_85plus", "pop_total"]].tolist() == [420, 11000]
    assert d.loc["43100", "share_85plus"] == pytest.approx(3.8)
    assert d.loc["43203", "share_85plus"] == pytest.approx(5.2)


def test_pop_85plus_share_prefecture_uses_wards():
    d, _ = _run("pop_85plus_share", unit="prefecture")
    # 都道府県は区・市町村の行を足す（政令市の合計行・郡・都道府県の行は使わない）
    assert d.loc["01", ["pop_85plus", "pop_total"]].tolist() == [1400, 35000]
    assert d.loc["43", ["pop_85plus", "pop_total"]].tolist() == [1180, 26000]
    assert d.loc["43", "share_85plus"] == pytest.approx(4.5)


# ---- 2040年の推計人口と増減 ---------------------------------------------------------------------

def test_projection_ratio_and_age_groups():
    d, notes = _run("population_projection_2040", unit="municipality")
    pj = pd.read_csv("tests/fixtures/ipss_projection_sample.csv", dtype={"code5": str}, encoding="utf-8-sig")
    sapporo = pj[pj.code5.isin(["01101", "01102"])].groupby("year")["pop_total"].sum()
    assert d.loc["01100", "pop_2025"] == sapporo[2025] and d.loc["01100", "pop_2040"] == sapporo[2040]
    assert d.loc["01100", "pop_ratio_2040"] == pytest.approx(round(sapporo[2040] / sapporo[2025], 3))
    # 年齢区分は5歳階級を足したもの（85歳以上は 85〜89・90〜94・95歳以上）
    yatsu = pj[(pj.code5 == "43202") & (pj.year == 2040)]
    assert d.loc["43202", "pop_85plus_2040"] == yatsu[["age_85_89", "age_90_94", "age_95plus"]].to_numpy().sum()
    assert d.loc["43202", "pop_15_64_2040"] == yatsu[[f"age_{a}" for a in demand.IPSS_AGES[3:13]]].to_numpy().sum()
    assert "acute_hub_per_300k" not in d.columns  # 急性期拠点機能の目安は構想区域・二次医療圏だけ
    assert any("全国" in n for n in notes)


def test_projection_acute_hub_columns():
    d, _ = _run("population_projection_2040", unit="koso_kuiki")
    for code, row in d.iterrows():
        assert row["acute_hub_per_300k"] == pytest.approx(round(row["pop_2040"] / 300_000, 2)), code
        assert row["acute_hub_per_200k"] == pytest.approx(round(row["pop_2040"] / 200_000, 2)), code


def test_projection_totals_agree_across_units():
    totals = {u: _run("population_projection_2040", unit=u)[0][["pop_2025", "pop_2040"]].sum().tolist()
              for u in ("koso_kuiki", "secondary_medical_area", "municipality", "prefecture")}
    assert len({tuple(v) for v in totals.values()}) == 1


# ---- 浜通り地域の按分 ---------------------------------------------------------------------------

def _hamadori_inputs():
    """浜通り地域（07999）の推計人口と、13市町村の国勢調査の人口（いわき市だけ年齢構成が違う）。"""
    ages = [f"age_{a}" for a in demand.IPSS_AGES]
    pj = []
    for year, k in ((2025, 1.0), (2040, 0.8)):
        for sex in ("male", "female"):
            vals = {c: 1000 * k for c in ages}
            vals["age_85_89"] = 1000 * (1.5 if year == 2040 else 1.0)  # 85〜89歳だけ増える
            pj.append({"code5": "07999", "kind": "9", "year": year, "sex": sex, **vals, "pop_total": sum(vals.values())})
    pj = pd.DataFrame(pj)
    census_cols = sorted({c for cs in projection.CENSUS_AGES.values() for c in cs})
    rows = []
    for code, name in demand.HAMADORI.items():
        for sex in ("total", "male", "female"):
            base = 30 if code == "07204" else 5  # いわき市が大きい
            vals = {c: base for c in census_cols}
            if code == "07204":
                vals["age_85_89"] = 10  # いわき市は85〜89歳が少ない
            rows.append({"level": 1, "category": sex, "municipality_code": code, "municipality_name": name,
                         **vals, "total": sum(vals.values())})
    return pj, pd.DataFrame(rows)


def test_hamadori_split_keeps_totals():
    pj, census = _hamadori_inputs()
    m, notes = projection.municipal(pj, census, (2025, 2040))
    assert set(m["code5"]) == set(demand.HAMADORI)
    by_year = m.groupby("year")["pop_total"].sum()
    for y in (2025, 2040):
        assert by_year[y] == pytest.approx(pj[pj.year == y]["pop_total"].sum())
    assert any("国勢調査" in n for n in notes)


def test_hamadori_split_follows_census_age_shares():
    pj, census = _hamadori_inputs()
    m = projection.municipal(pj, census, (2025, 2040))[0].set_index(["code5", "year"])
    # 85〜89歳の割合：いわき市 10 ÷ (10 + 12 × 5) = 1/7
    iwaki_85 = m.loc[("07204", 2025), "pop_85plus"]
    soma_85 = m.loc[("07209", 2025), "pop_85plus"]
    # 85歳以上 = 85〜89歳（いわき市は1/7、ほかは各1/14）＋ 90〜94歳・95歳以上（いわき市は 30 ÷ 90 = 1/3、ほかは各1/18）
    assert iwaki_85 == pytest.approx(2000 / 7 + 2 * 2000 / 3)
    assert soma_85 == pytest.approx(2000 / 14 + 2 * 2000 / 18)
    # 増減の率は、男女・年齢階級ごとには13市町村で同じ。年齢構成が違うので、総人口の率は違ってよい
    r = lambda c, col: m.loc[(c, 2040), col] / m.loc[(c, 2025), col]  # noqa: E731
    assert r("07204", "pop_15_64") == pytest.approx(r("07209", "pop_15_64")) == pytest.approx(0.8)
    assert r("07204", "pop_85plus") != pytest.approx(r("07209", "pop_85plus"))


def test_hamadori_requires_all_municipalities():
    pj, census = _hamadori_inputs()
    with pytest.raises(ValueError, match="浜通り"):
        projection.municipal(pj, census[census.municipality_code != "07546"], (2025, 2040))


# ---- ファネルを作らない値の種類 -----------------------------------------------------------------

def test_funnel_can_be_turned_off():
    df = pd.DataFrame({"area_code": ["01", "02", "03", "04"], "n": [90, 80, 120, 70], "d": [100, 100, 100, 100]})
    df["v"] = df["n"] / df["d"]
    m = {"column": "v", "kind": "rate", "numerator": "n", "denominator": "d", "scale": 1, "digits": 3}
    on = compare.view_parts(df, [m], "area_code", "prefecture", None)["v"]
    off = compare.view_parts(df, [{**m, "funnel": False}], "area_code", "prefecture", None)["v"]
    assert on["funnel"] is not None and off["funnel"] is None
    assert off["refs"] == on["refs"]  # 差と比は作る
