"""介護サービスの指標（訪問看護・訪問リハ・通所介護・通所リハ・短期入所生活介護）を、
合成サンプル（tests/fixtures/kaigo_jigyosho_services_sample.csv）で手計算と照合する。

人口（65歳以上）：札幌市は市の合計行 10000、熊本市は区の足し上げ 1500+1200=2700、八代市 2000、人吉市 1000。
"""

import pytest

from chiiki_od import runner


def _run(card_id, **options):
    mod = runner.load_module(card_id)
    res, notes = mod.compute(**mod.load_inputs(sample=True), **options)
    return res.set_index("area_code"), notes


def test_visiting_nursing():
    d, notes = _run("visiting_nursing_offices_per_65plus")
    assert list(d.index) == ["01100", "43100", "43202", "43203"]  # 人口0の色丹村は除く
    assert d.loc["01100", ["offices", "offices_medical"]].tolist() == [2, 1]
    assert d.loc["01100", "offices_per_10k_65plus"] == pytest.approx(2.0)
    # 熊本市：同じ事業所番号の本体とサテライト（中央区・西区）は1件
    assert d.loc["43100", "offices"] == 1
    assert d.loc["43100", "offices_per_10k_65plus"] == pytest.approx(3.704)
    assert d.loc["43202", ["offices", "offices_medical"]].tolist() == [1, 1]
    assert d.loc["43203", "offices_per_10k_65plus"] == pytest.approx(0.0)  # 事業所0でも残る
    assert any("重複" in n for n in notes)


def test_visiting_nursing_ward_level():
    d, _ = _run("visiting_nursing_offices_per_65plus", ward_level=True)
    assert "01100" not in d.index
    assert d.loc["01101", "offices_per_10k_65plus"] == pytest.approx(3.333)
    assert d.loc["43101", "offices"] == 1  # 重複は先に出た行（中央区）で数える
    assert d.loc["43103", "offices"] == 0


def test_visiting_rehab_breakdown():
    d, _ = _run("visiting_rehab_offices_per_65plus")
    assert d.loc["43202", ["offices", "offices_medical", "offices_roken"]].tolist() == [2, 1, 1]
    assert d.loc["43202", "offices_per_10k_65plus"] == pytest.approx(10.0)
    assert d.loc["43100", ["offices", "offices_medical", "offices_roken"]].tolist() == [1, 0, 0]
    assert d.loc["01100", "offices"] == 0


def test_day_service_includes_community_type():
    d, notes = _run("day_service_offices_per_65plus")
    # 札幌市：通所介護1（中央区）＋地域密着型1（北区）
    assert d.loc["01100", ["offices", "offices_regular", "offices_community"]].tolist() == [2, 1, 1]
    # 八代市：同じ事業所番号が通所介護と地域密着型の両方にあり、それぞれ数える
    assert d.loc["43202", ["offices", "offices_regular", "offices_community"]].tolist() == [2, 1, 1]
    assert d.loc["43202", "offices_per_10k_65plus"] == pytest.approx(10.0)
    assert d.loc["43203", "offices_per_10k_65plus"] == pytest.approx(10.0)
    assert d.loc["43100", "offices"] == 0
    joined = " ".join(notes)
    assert "都道府県コード" in joined and "別のサービスで同じ事業所番号" in joined


def test_day_rehab():
    d, notes = _run("day_rehab_offices_per_65plus")
    assert d.loc["43202", ["offices", "offices_medical", "offices_roken"]].tolist() == [1, 0, 1]
    assert d.loc["43100", ["offices", "offices_medical"]].tolist() == [1, 1]
    assert d.loc["43100", "offices_per_10k_65plus"] == pytest.approx(3.704)
    assert any("読めない" in n for n in notes)


def test_short_stay():
    d, _ = _run("short_stay_offices_per_65plus")
    assert d.loc["01100", "offices_per_10k_65plus"] == pytest.approx(1.0)
    assert d.loc["43203", "offices_per_10k_65plus"] == pytest.approx(10.0)
    assert d["offices"].sum() == 2


def test_units_for_care_offices():
    """二次医療圏・構想区域・都道府県には、区単位の事業所数と人口をまとめる。"""
    d, notes = _run("visiting_nursing_offices_per_65plus", unit="koso_kuiki")
    # 札幌（区の人口 3000+4000）：中央区1・北区1
    assert d.loc["0104", ["area_name", "offices", "pop_65plus"]].tolist() == ["札幌", 2, 7000]
    assert d.loc["0104", "offices_per_10k_65plus"] == pytest.approx(2.857)
    s, _ = _run("visiting_nursing_offices_per_65plus", unit="secondary_medical_area")
    assert s.loc["0104", "offices"] == 2
    p, _ = _run("short_stay_offices_per_65plus", unit="prefecture")
    assert p.loc["43", ["area_name", "pop_65plus"]].tolist() == ["熊本県", 1500 + 1200 + 2000 + 1000]
    assert any("事業所が0の都道府県" in n for n in _run("short_stay_offices_per_65plus", unit="prefecture")[1])


def test_scripts_default_to_first_unit():
    """compute の unit の既定値は、指標カードの output.units の先頭（初期表示の単位）と同じ。"""
    import inspect

    from chiiki_od import specs

    for p in specs.card_files():
        card = specs.load_card(p.stem)
        if not specs.multi_unit(card):
            continue
        params = inspect.signature(runner.load_module(p.stem).compute).parameters
        assert "unit" in params, p.stem
        assert params["unit"].default == specs.units(card)[0], p.stem


def test_old_ward_codes_are_read_as_current():
    """浜松市の旧区のコード（2024年1月の再編前）は、構想区域にまとめるときにいまの区のコードに読み替える。"""
    import pandas as pd

    from chiiki_od import areas

    units = pd.DataFrame({"municipality_code": ["22131", "22137", "22138"], "n": [1, 2, 4]})
    out, notes = areas.to_unit(units, ["n"], "koso_kuiki")
    assert out.set_index("area_code").loc["2208", "n"] == 7  # 西部
    assert any("古い市区町村コード 2 件" in n for n in notes)
