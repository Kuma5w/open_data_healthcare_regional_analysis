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
