"""病床機能報告を使う見本指標を、合成サンプルで手計算と照合する（集計単位ごと）。

合成サンプル（tests/fixtures/bfr_ward_sample.csv）の病院：
  F001 中央第一病院（札幌市中央区）：高度急性期50・急性期100・回復期50（一般40＋療養10）
  F002 北リハビリ病院（札幌市北区）：慢性期60・休棟30
  F003 熊本中央病院（熊本市中央区）：急性期80   F004 西区ケア病院（熊本市西区）：回復期24
  F005 人吉療養病院（人吉市、球磨）：慢性期40   F006 八代総合病院（八代市）：回復期30・急性期70
"""

import pytest

from chiiki_od import runner


def _run(card_id, **options):
    mod = runner.load_module(card_id)
    res, notes = mod.compute(**mod.load_inputs(sample=True), **options)
    return res.set_index("area_code"), notes


def test_recovery_bed_share():
    d, notes = _run("recovery_bed_share")  # 初期表示は構想区域
    # 札幌：高度急性期50・急性期100・回復期50（一般40＋療養10）・慢性期60、休棟30は分母に入れない
    assert d.loc["0104", ["beds_recovery", "beds_active", "beds_closed"]].tolist() == [50, 260, 30]
    assert d.loc["0104", "area_name"] == "札幌"
    assert d.loc["0104", "recovery_share_pct"] == pytest.approx(19.2)
    assert d.loc["4312", "recovery_share_pct"] == pytest.approx(23.1)
    assert d.loc["4308", "recovery_share_pct"] == pytest.approx(30.0)
    assert d.loc["4310", "recovery_share_pct"] == pytest.approx(0.0)  # 回復期0でも区域は残る
    assert any("全体の回復期の割合" in n for n in notes)


def test_recovery_bed_share_other_units():
    sec, _ = _run("recovery_bed_share", unit="secondary_medical_area")
    assert sec.loc["0104", "area_name"] == "札幌" and sec.loc["0104", "beds_active"] == 260
    pref, _ = _run("recovery_bed_share", unit="prefecture")
    assert pref.loc["43", "area_name"] == "熊本県"
    assert pref.loc["43", ["beds_recovery", "beds_active"]].tolist() == [54, 244]
    muni, _ = _run("recovery_bed_share", unit="municipality")
    # 政令市は市にまとめる（札幌市の2病院、熊本市の2病院）
    assert muni.loc["01100", ["area_name", "beds_active"]].tolist() == ["札幌市", 260]
    assert muni.loc["43100", ["area_name", "beds_recovery", "beds_active"]].tolist() == ["熊本市", 24, 104]
    assert muni.loc["43202", "recovery_share_pct"] == pytest.approx(30.0)


def test_recovery_bed_share_by_facility():
    d, notes = _run("recovery_bed_share", unit="facility")
    assert list(d.index) == ["01-F001", "01-F002", "43-F003", "43-F004", "43-F005", "43-F006"]
    f1 = d.loc["01-F001"]
    assert f1["area_name"] == "中央第一病院" and f1["municipality_name"] == "札幌市中央区"
    assert f1["koso_kuiki_name"] == "札幌" and f1["secondary_area_name"] == "札幌"
    assert f1["medical_code_ika"] == "0110000001" and f1["od_facility_code"] == "F001"
    assert f1[["beds_high_acute", "beds_acute", "beds_recovery", "beds_active"]].tolist() == [50, 100, 50, 200]
    assert f1["recovery_share_pct"] == pytest.approx(25.0)
    assert d.loc["01-F002", ["beds_active", "beds_closed"]].tolist() == [60, 30]
    assert d.loc["43-F004", "recovery_share_pct"] == pytest.approx(100.0)
    # 病院ごとの合計は、構想区域の合計と同じ
    koso, _ = _run("recovery_bed_share")
    assert d["beds_active"].sum() == koso["beds_active"].sum()


def test_recovery_beds_per_75plus():
    d, _ = _run("recovery_beds_per_100k_75plus")
    # 人口は区の行を足す（政令市の合計行・郡の合計行・男女別の行は使わない）
    assert d.loc["0104", "pop_75plus"] == 1800 + 2200
    assert d.loc["0104", "recovery_beds_per_100k_75plus"] == pytest.approx(1250.0)
    assert d.loc["4312", "pop_75plus"] == 900 + 700
    assert d.loc["4312", "recovery_beds_per_100k_75plus"] == pytest.approx(1500.0)
    assert d.loc["4308", "recovery_beds_per_100k_75plus"] == pytest.approx(2500.0)
    assert d.loc["4310", "recovery_beds_per_100k_75plus"] == pytest.approx(0.0)


def test_recovery_beds_per_75plus_other_units():
    pref, _ = _run("recovery_beds_per_100k_75plus", unit="prefecture")
    # 熊本県：回復期 24＋30、75歳以上人口は区と市町村の行の合計（900+700+1200+600）
    assert pref.loc["43", ["beds_recovery", "pop_75plus"]].tolist() == [54, 3400]
    muni, notes = _run("recovery_beds_per_100k_75plus", unit="municipality")
    # 札幌市は市の合計行（6000）を使う。人吉市は病院はあるが回復期0
    assert muni.loc["01100", ["beds_recovery", "pop_75plus"]].tolist() == [50, 6000]
    assert muni.loc["43203", "recovery_beds_per_100k_75plus"] == pytest.approx(0.0)


def test_recovery_bed_share_trend_matches_snapshot_in_2025():
    # 推移の指標の最新の時点（2025年）は、回復期病床の割合（令和7年度）と同じ値
    t, notes = _run("recovery_bed_share_trend")
    now, _ = _run("recovery_bed_share")
    last = t[t["report_year"] == "2025年"]
    cols = ["beds_recovery", "beds_active", "beds_closed", "recovery_share_pct"]
    assert last[cols].sort_index().equals(now[cols].sort_index())
    assert sorted(t["report_year"].unique()) == ["2021年", "2022年", "2023年", "2024年", "2025年"]
    assert sum("全体の回復期の割合" in n for n in notes) == 5
    # 合成サンプルでは、さかのぼるほど一般病床を3%ずつ多くしている
    first = t[t["report_year"] == "2021年"]
    assert first.loc["0104", "beds_active"] > last.loc["0104", "beds_active"]


def test_recovery_bed_share_trend_secondary_uses_current_areas():
    # 二次医療圏は構想区域から令和7年度の二次医療圏に読み替える（令和3年度の病棟票には列がない）
    mod = runner.load_module("recovery_bed_share_trend")
    inp = mod.load_inputs(sample=True)
    inp["wards_2021"] = inp["wards_2021"].drop(columns=["secondary_area_code", "secondary_area_name"])
    t, _ = mod.compute(unit="secondary_medical_area", **inp)
    assert set(t.loc[t["report_year"] == "2021年", "area_code"]) == set(t.loc[t["report_year"] == "2025年", "area_code"])


def test_past_ward_columns_are_read_as_r7():
    # 令和3年度の病棟票は、医療機能 w012・一般病床の許可病床 w015・療養病床の許可病床 w019（令和7年度は w016・w019・w023）
    import pandas as pd

    from chiiki_od import bfr

    r3 = pd.DataFrame({"pref_code": ["43"], "koso_kuiki_code": ["4302"], "w012": ["回復期"], "w015": [40], "w016": [38], "w019": [10]})
    got = bfr.as_r7_columns(r3, "ward", "r3")
    assert got.loc[0, ["w016", "w019", "w023"]].tolist() == ["回復期", 40, 10]
    assert list(got.columns).count("w016") == 1  # 令和3年度の w016（一般病床の最大使用病床数）は落とす
    for report in ("r3", "r4", "r5", "r6", "r7"):
        assert {"w016", "w019", "w023"} <= set(bfr.item_map("ward", report).values())


def test_recovery_beds_per_75plus_trend_matches_snapshot_in_2025():
    # 75歳以上人口あたりの推移も、最新の時点（2025年）は令和7年度の指標と同じ値
    t, notes = _run("recovery_beds_per_100k_75plus_trend")
    now, _ = _run("recovery_beds_per_100k_75plus")
    last = t[t["report_year"] == "2025年"]
    cols = ["beds_recovery", "pop_75plus", "recovery_beds_per_100k_75plus"]
    assert last[cols].sort_index().equals(now[cols].sort_index())
    assert sum("全体" in n for n in notes) == 5
    # 合成サンプルでは、さかのぼるほど75歳以上人口を2%ずつ少なくしている
    first = t[t["report_year"] == "2021年"]
    assert first.loc["0104", "pop_75plus"] < last.loc["0104", "pop_75plus"]
    for unit in ("secondary_medical_area", "municipality", "prefecture"):
        u, _ = _run("recovery_beds_per_100k_75plus_trend", unit=unit)
        assert sorted(u["report_year"].unique()) == ["2021年", "2022年", "2023年", "2024年", "2025年"]
