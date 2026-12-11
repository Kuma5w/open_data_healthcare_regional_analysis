"""病院の救急・手術の実績（chiiki_od.acute_care と、救急車・全身麻酔・夜間休日の3指標）を、合成サンプルで確かめる。"""

import json

import pytest

from chiiki_od import acute_care, results, runner, specs


@pytest.fixture(scope="module")
def inputs():
    return acute_care.load_inputs(sample=True)


def test_acute_ab_rules(inputs):
    ab, notes = acute_care.acute_ab(inputs["hospitals"], inputs["population"])
    by = dict(zip(inputs["hospitals"]["od_facility_code"], ab, strict=True))
    assert by["100001"] == "A" and by["100008"] == "A"            # 救急 2,000以上かつ全麻 1,200以上
    assert by["100002"] == "B（b1）"                               # 救急 1,500以上（全麻は少ない）
    assert by["100003"] == "B（b2）"                               # 救急 500以上かつ全麻 500以上
    assert by["100005"] == "B（b3）"                               # 人口20万人未満の二次医療圏で最多かつ1,000以上
    assert by["100004"] == "" and by["100006"] == "" and by["100007"] == ""
    assert by["100009"].startswith("判定できない")                  # 救急 500以上だが全麻が分からない
    assert any("届出の区分ではない" in n for n in notes)


def test_concentration_and_counts(inputs):
    mod = runner.load_module("ambulance_per_100k")
    k, notes = mod.compute(**inputs, unit="koso_kuiki")
    d = k.set_index("area_code")
    # 熊本・上益城：3,000＋1,600＋600＋100＝5,300。最多の病院 3,000 ÷ 5,300＝56.6％、多い順に 3,000＋1,600 で8割（4,240）に届く
    assert d.loc["4312", "ambulance"] == 5300 and d.loc["4312", "top_share_pct"] == 56.6
    assert d.loc["4312", "hospitals_80pct"] == 2 and d.loc["4312", "hospitals_with"] == 4
    assert d.loc["4312", "hospitals_acute_a"] == 1 and d.loc["4312", "hospitals_acute_b"] == 2
    assert d.loc["4312", "ambulance_per_100k"] == round(5300 / 11000 * 100000, 1)
    # 救急車 ÷ 全身麻酔（全麻の分からない病院は0として足す）
    assert d.loc["4312", "ambulance_ga_ratio"] == round(5300 / 2450, 2)
    # 救急車の受け入れのない区域：割合と8割の病院の数は空
    assert d.loc["4310", "ambulance"] == 0 and d.loc["4310", "top_share_pct"] is pd_na()
    assert any("有床診療所は含めない" in n for n in notes)


def pd_na():
    import pandas as pd

    return pd.NA


def test_facility_rank_and_share(inputs):
    mod = runner.load_module("ga_surgeries_per_100k")
    f, _ = mod.compute(**inputs, unit="facility")
    d = f.set_index("od_facility_code")
    assert d.loc["100001", "area_code"] == "43-100001" and d.loc["100001", "area_name"] == "中央総合病院（架空）"
    # 熊本・上益城の全身麻酔：1,500・300・600・50（計 2,450）
    assert d.loc["100001", "koso_rank"] == 1 and d.loc["100003", "koso_rank"] == 2 and d.loc["100004", "koso_rank"] == 4
    assert d.loc["100001", "koso_share_pct"] == round(1500 / 2450 * 100, 1)
    assert d.loc["100006", "ga_surgeries"] is pd_na() and d.loc["100001", "acute_ab"] == "A"
    assert d.loc["100001", "designation"] == "三次・二次・告示"


def test_night_holiday(inputs):
    mod = runner.load_module("night_holiday_visits_per_100k")
    p, _ = mod.compute(**inputs, unit="prefecture")
    d = p.set_index("area_code")
    # 熊本県：夜間 8,950＋休日 6,340＝15,290、うち直ちに入院 1,375＋1,015＝2,390
    assert d.loc["43", "night_holiday_visits"] == 15290 and d.loc["43", "admitted"] == 2390
    assert d.loc["43", "admitted_pct"] == round(2390 / 15290 * 100, 1)
    assert "hospitals_acute_a" not in p.columns


def test_facility_unit_shows_counts_only(tmp_path):
    card = specs.load_card("ambulance_per_100k")
    assert [m["kind"] for m in results.measures(card, "facility")] == ["count"]
    assert [m["kind"] for m in results.measures(card, "koso_kuiki")] == ["rate", "count"]
    doc = json.loads(results.export("ambulance_per_100k", sample=True, out_dir=tmp_path).read_text(encoding="utf-8"))
    fac = [c["name"] for c in doc["views"]["facility"]["columns"]]
    # 医療機関の単位には人口と人口あたりの値の列を出さない（すべて空なので外す）
    assert "pop_total" not in fac and "ambulance_per_100k" not in fac and "acute_ab" in fac
    assert "pop_total" in [c["name"] for c in doc["views"]["koso_kuiki"]["columns"]]


def test_measure_units_must_be_card_units():
    card = specs.load_card("ambulance_per_100k")
    card["output"]["measures"][0]["units"] = ["koso_kuiki", "hospital"]
    errs = specs._unit_errors(card, "x")
    assert any("hospital" in e for e in errs)
    card["output"]["measures"] = [card["output"]["measures"][0] | {"units": ["koso_kuiki"]}]
    errs = specs._unit_errors(card, "x")
    assert any("facility" in e and "値の種類" in e for e in errs)


def test_unit_skip_columns_must_be_empty(inputs):
    card = specs.load_card("ambulance_per_100k")
    assert results.unit_skip(card, "facility") == {"ambulance_per_100k", "pop_total"}
    assert results.unit_skip(card, "koso_kuiki") == set()
    assert "pop_total" not in [c["name"] for c in results.view_columns(card, "facility")]
    mod = runner.load_module("ambulance_per_100k")
    f, notes = mod.compute(**inputs, unit="facility")
    results.make_view(card, "facility", f.drop(columns=["pop_total"]), notes, {}, False)   # 返さなくてもよい
    with pytest.raises(ValueError, match="値があります"):
        results.make_view(card, "facility", f.assign(pop_total=1), notes, {}, False)


def test_emergency_surgeries(inputs):
    """緊急手術の件数の目安＝手術の休日・時間外・深夜加算の合計。様式2 のない病院は欠損（地域では0として足す）。"""
    h = inputs["hospitals"].set_index("od_facility_code")
    assert h.loc["100001", "emergency_surgeries"] == 60 + 120 + 90
    assert h.loc["100006", "emergency_surgeries"] is pd_na()
    mod = runner.load_module("emergency_surgeries_per_100k")
    k, notes = mod.compute(**inputs, unit="koso_kuiki")
    d = k.set_index("area_code")
    # 熊本・上益城：270＋40＋60＋2＝372（休日85・時間外167・深夜120）、手術総数 6,300
    assert d.loc["4312", ["emergency_surgeries", "surgery_holiday", "surgery_overtime", "surgery_night"]].tolist() == [372, 85, 167, 120]
    assert d.loc["4312", "emergency_surgeries_per_100k"] == round(372 / 11000 * 100000, 1)
    assert d.loc["4312", "emergency_share_pct"] == round(372 / 6300 * 100, 1)
    # 最多の病院 270 ÷ 372＝72.6％、多い順に 270＋60 で8割に届く
    assert d.loc["4312", "top_share_pct"] == 72.6 and d.loc["4312", "hospitals_80pct"] == 2
    assert any("加算の件数が分からない病院 2" in n for n in notes)
    f, _ = mod.compute(**inputs, unit="facility")
    g = f.set_index("od_facility_code")
    assert g.loc["100001", "koso_rank"] == 1 and g.loc["100001", "koso_share_pct"] == 72.6
    assert g.loc["100006", "emergency_surgeries"] is pd_na()
