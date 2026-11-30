"""年齢調整・2040年の需要・可住地面積・地域類型（chiiki_od.demand）と、その元データのパーサーのテスト。"""

from __future__ import annotations

import pandas as pd
import pytest

from chiiki_od import demand, runner, specs


def _ps_line(name: str, base: int) -> str:
    vals = [str(base * (i + 1)) for i in range(14)]
    vals[3] = "-"  # 記号「-」は0
    return ",".join([name, *vals, *vals, *vals])


def test_parse_patient_survey_table(tmp_path):
    head = ",総数," + ",".join(["０～４歳", "　５～１４", "１５～２４", "２５～３４", "３５～４４", "４５～５４", "５５～６４",
                                  "６５～７４", "７５～８４", "８５歳以上", "６５歳以上（再掲）", "７０歳以上（再掲）", "７５歳以上（再掲）"])
    head = head + ",総数," + head[4:] + ",総数," + head[4:]
    text = "\n".join([
        "令和５年,患者調査,令和５年１０月,",
        "都道府県編　第４０表（その２）,受療率（人口１０万対）（入院）",
        "注：（１）　全国には、住所不詳を含む。",
        ",総数,,,,,,,,,,,,,,男,,,,,,,,,,,,,,女,,,,,,,,,,,,,",
        head,
        "全国",
        _ps_line("総数", 10),
        _ps_line("Ⅴ　精神及び行動の障害", 2),
        _ps_line("　う蝕", 1),
        "熊本",
        _ps_line("総数", 20),
    ])
    p = tmp_path / "tb0040.csv"
    p.write_bytes(text.encode("cp932"))
    df, title = demand.parse_patient_survey_table(p, "inpatient")
    assert "受療率" in title
    assert set(df["region"]) == {"全国", "熊本"}
    assert set(df["category"]) == {"総数", "Ⅴ　精神及び行動の障害", "う蝕"}
    assert df.loc[df["category"] == "う蝕", "level"].unique().tolist() == [1]
    # 再掲（65歳以上など）は除き、年齢階級10＋総数の11列 × 性3
    assert len(df[(df["region"] == "全国") & (df["category"] == "総数")]) == 33
    nat = df[(df["region"] == "全国") & (df["category"] == "総数") & (df["sex"] == "male")].set_index("age")["rate"]
    assert nat["total"] == 10 and nat["00_04"] == 20 and nat["15_24"] == 0  # 「-」は0
    assert nat["85plus"] == 110


def test_parse_patient_survey_table_rejects_other_layout(tmp_path):
    p = tmp_path / "x.csv"
    p.write_bytes(",総数,０～４歳,５～９歳\n全国\n総数,1,2,3\n".encode("cp932"))
    with pytest.raises(ValueError, match="表頭"):
        demand.parse_patient_survey_table(p, "inpatient")


def test_parse_ltc_recipients(tmp_path, monkeypatch):
    lines = ["介護給付費等実態統計,令和8（2026）年7月審査分,,", "月報第３表　受給者数，要介護（要支援）状態区分・性・年齢階級別",
             ",,受給者数" + ",受給者数" * 7, ",,千人" + ",千人" * 7, ",,総数,a,b,c,d,e,f,g", ",,,要支援１,要支援２,要介護１,要介護２,要介護３,要介護４,要介護５"]
    for sex in ("受給者総数", "男", "女"):
        for age in ("計", "40～64歳", "65～69", "70～74", "75～79", "80～84", "85～89", "90～94", "95歳以上"):
            lines.append(f"{sex},{age},1.5,0.1,0.1,0.2,0.2,0.3,0.3,0.3")
    raw = tmp_path / "main.csv"
    raw.write_bytes("\n".join(lines).encode("cp932"))
    monkeypatch.setattr("chiiki_od.fetch.raw_path", lambda *_: raw)
    df, rep = demand.parse_ltc_recipients({"id": "ltc", "files": [{"key": "main", "encoding": "cp932"}]})
    assert len(df) == 27 and rep["recipients_total"] == 1500  # 千人単位を人に直す
    assert df[(df["sex"] == "male") & (df["age"] == "95plus")]["care5"].iat[0] == 300


def _tables():
    return demand.load_inputs("population_jumin_r8", sample=True)


def test_weights_split_dental_from_outpatient():
    t = _tables()
    total = demand.weights("outpatient_medical", t["rates"], t["ltc"], t["pop_age"])
    dental = demand.weights("dental", t["rates"], t["ltc"], t["pop_age"])
    rates = t["rates"]
    out_total = rates[(rates["setting"] == "outpatient") & (rates["category"] == "総数") & (rates["sex"] == "male")
                      & (rates["age"] == "65_74")]["rate"].iat[0]
    assert total["male"]["65_74"] + dental["male"]["65_74"] == pytest.approx(out_total / 100_000)


def test_weights_min_age_and_ltc_rates():
    t = _tables()
    w = demand.weights("inpatient", t["rates"], t["ltc"], t["pop_age"], min_age=75)
    assert set(w["male"]) == {"75_84", "85plus"}
    ltc = demand.weights("ltc", t["rates"], t["ltc"], t["pop_age"], min_age=65)
    assert "40_64" not in ltc["female"]
    nat = t["pop_age"][(t["pop_age"]["level"] == "national") & (t["pop_age"]["sex"] == "male")]
    assert ltc["male"]["70_74"] == pytest.approx(9000 / float(nat["age_70_74"].iat[0]))  # 受給者数 ÷ 全国の人口


def test_expected_uses_both_sexes():
    pop = pd.DataFrame([{"code5": "1", "sex": "male", "age_75_79": 100, "age_80_84": 0},
                        {"code5": "1", "sex": "female", "age_75_79": 0, "age_80_84": 50}])
    w = {"male": {"75_84": 0.1}, "female": {"75_84": 0.2}}
    assert demand.expected(pop, w, "inpatient")["1"] == pytest.approx(100 * 0.1 + 50 * 0.2)


def test_growth_gives_hamadori_municipalities_the_region_ratio():
    rows = []
    for code, kind in (("07999", "9"), ("07201", "2")):
        for year, n in ((2025, 1000), (2040, 800 if code == "07999" else 1100)):
            for sex in ("male", "female"):
                rows.append({"code5": code, "kind": kind, "year": year, "sex": sex, "age_75_79": n, "age_80_84": 0})
    w = {"male": {"75_84": 0.1}, "female": {"75_84": 0.1}}
    g, notes = demand._growth(pd.DataFrame(rows), w, "inpatient")
    assert g["07204"] == pytest.approx(0.8) and g["07564"] == pytest.approx(0.8)  # いわき市・飯舘村
    assert g["07201"] == pytest.approx(1.1) and "07999" not in g.index
    assert any("浜通り" in n for n in notes)


def test_land_uses_city_value_only_when_wards_share_one_area():
    land = pd.DataFrame([
        {"code5": "43100", "name": "熊本市", "level": "designated_city", "total_area_km2": 390.0, "habitable_area_km2": 250.0},
        {"code5": "43101", "name": "中央区", "level": "ward", "total_area_km2": 25.0, "habitable_area_km2": 25.0},
        {"code5": "43103", "name": "西区", "level": "ward", "total_area_km2": 89.0, "habitable_area_km2": None},
        {"code5": "13100", "name": "特別区部", "level": "aggregate", "total_area_km2": 627.0, "habitable_area_km2": 627.0},
    ])
    out, notes = demand._land(land, "koso_kuiki", False)
    assert out.set_index("area_code")["habitable_km2"]["4312"] == 250  # 熊本市の区はすべて熊本・上益城
    assert any("市の値" in n for n in notes)
    # 都道府県の単位：特別区部の合計行は使わない
    pref, _ = demand._land(land, "prefecture", False)
    assert "13" not in set(pref["area_code"])


@pytest.mark.parametrize(
    "pop, density, kind",
    [(1_000_000, 50, "metro"), (300_000, 2_000, "metro"), (200_000, 10, "regional"), (150_000, 200, "regional"),
     (150_000, 199.9, "sparse"), (99_999, 1_999, "sparse"), (None, 100, None)],
)
def test_area_type_rule(pop, density, kind):
    assert demand.classify(pop if pop is not None else float("nan"), density) == kind


def test_adjusted_values_follow_the_demand_ratio():
    """年齢調整した値 = 人口あたりの値 ÷ 需要の比（丸めの差だけ）。可住地面積あたりは分子 ÷ 面積 × 100。"""
    df, notes, _ = runner.execute("hospitals_per_100k", sample=True, unit="koso_kuiki")
    ok = df[df["demand_ratio"].notna()]
    assert (ok["hospitals_adj"].astype(float) - ok["hospitals_per_100k"].astype(float) / ok["demand_ratio"].astype(float)).abs().max() < 0.05
    assert (ok["hospitals_per_100km2"].astype(float) - ok["hospitals"].astype(float) / ok["habitable_km2"].astype(float) * 100).abs().max() < 0.01
    assert any("需要の重み" in n for n in notes)


@pytest.mark.parametrize(
    "card_id",
    ["hospitals_per_100k", "general_clinics_per_100k", "dental_clinics_per_100k", "psychiatric_beds_per_100k",
     "recovery_beds_per_100k_75plus", "homecare_offices_per_65plus", "day_service_offices_per_65plus",
     "visiting_nursing_offices_per_65plus", "visiting_rehab_offices_per_65plus", "day_rehab_offices_per_65plus",
     "short_stay_offices_per_65plus"],
)
def test_cards_declare_the_three_measures(card_id):
    card = specs.load_card(card_id)
    kinds = [m["kind"] for m in card["output"]["measures"]]
    assert kinds == ["rate", "count", "adjusted", "future", "area"]
    assert set(demand.DATASETS) - {"ltc_recipients_r8"} <= set(card["datasets"])
    for unit in specs.units(card):
        df, _, _ = runner.execute(card_id, sample=True, unit=unit)
        assert [c["name"] for c in card["output"]["columns"]] == list(df.columns), unit


def test_check_requires_parts_for_new_kinds():
    card = specs.load_card("hospitals_per_100k")
    card["output"]["measures"][2] = {"column": "hospitals_adj", "kind": "adjusted"}
    errs = specs._unit_errors(card, "x")
    assert any("numerator・denominator・scale" in e for e in errs)
