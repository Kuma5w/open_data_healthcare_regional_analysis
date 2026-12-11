"""DPC「退院患者調査」の処理（chiiki_od.dpc）と指標 dpc_discharges_per_100k のテスト（合成サンプル）。"""

from __future__ import annotations

import importlib.util

import pandas as pd
import pytest

from chiiki_od import dpc, paths


@pytest.fixture(scope="module")
def hosp():
    e, notes = dpc.load_hospitals(sample=True)
    return e.set_index("kokuji"), notes


def _indicator():
    spec = importlib.util.spec_from_file_location("ind", paths.ROOT / "indicators" / "dpc_discharges_per_100k.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_merger_is_summed_without_annualizing(hosp):
    e, _ = hosp
    m = e.loc["90004"]
    # 合併前の10か月分（900件・300件）と合併後の2か月分（250件）を足すだけ。行ごとに年換算すると 1080+360+1500=2940件に膨らむ
    assert m["discharges"] == 1450 and m["discharges_reported"] == 1450
    assert m["annual_factor"] == 1.0 and not m["annualized"]
    assert m["months"] == 12 and m["members"] == 3
    assert m["facility_name"] == "八代統合病院（架空）"  # 合併後の名前
    assert m["change"].startswith("合併（2025-04-01）") and "八代B病院（架空）" in m["change"]
    assert m["mdc05"] == 1050 and m["mdc06"] == 400


def test_partial_months_are_annualized(hosp):
    e, notes = hosp
    n = e.loc["04001"]
    assert n["annual_factor"] == 4.0 and n["annualized"]
    assert n["discharges_reported"] == 100 and n["discharges"] == 400
    assert n["mdc07"] == 240 and n["surgery"] == 200
    assert n["per_month"] == pytest.approx(33.3)
    assert any("年換算した（報告どおりの件数 100件 → 400件）" in x for x in notes)


def test_split_is_flagged_not_annualized(hosp):
    e, _ = hosp
    assert e.loc["90011", "change"] == "分割（2024-12-01）" and e.loc["90011", "discharges"] == 600
    assert e.loc["04002", "change"] == "分割（2024-12-01）" and e.loc["04002", "annual_factor"] == 1.0


def test_link_to_previous_year(hosp):
    e, _ = hosp
    assert e.loc["90001", "link"] == "つながる" and e.loc["90001", "change_pct"] == pytest.approx(4.2)
    # 令和5年度は6か月分の1000件 → 年換算2000件
    assert e.loc["90002", "dpc_discharges_r5"] == 2000 and e.loc["90002", "change_pct"] == pytest.approx(-60.0)
    assert e.loc["04001", "link"] == "令和6年度から参加"
    assert e.loc["90004", "link"] == "合併・分割（令和6年度）"
    assert e.loc["90009", "link"] == "令和5年度の行が1つに決まらない"  # 令和5年度の合併で同じ告示番号が2行
    assert e.loc["90012", "link"] == "つながる" and e.loc["90012", "same_name"] is False
    assert not e.loc["90008", "in_panel"]  # 両年度とも0件
    assert set(e.index[e["in_panel"]]) == {"90001", "90002", "90012"}


def test_masked_mdc_follows_publication_rule(hosp):
    e, _ = hosp
    m = dpc.masked_mdc(e.reset_index())
    m.index = e.index
    assert pd.isna(m.loc["90001", "mdc15"])  # 5件
    assert pd.isna(m.loc["90001", "mdc02"])  # 0件も伏せる（公表の表は10症例未満と0件を「-」）
    assert m.loc["90001", "mdc06"] == 2000
    assert m.loc["04001", "mdc07"] == 240  # 年換算の前が60件なので出す


def test_parse_mergers_corrects_tsuban_from_overview():
    ov = pd.DataFrame({"kokuji": ["30606", "02060", "02096"], "tsuban": ["30592", "02098", "02100"],
                       "facility_name": ["新潟県立新発田病院", "新潟県立リウマチセンター", "別の病院"]})
    rows = [["合併/分割", "", "合併分割 前", "", "", "合併分割 後", "", "", "使用データ"],
            ["", "", "告示番号", "通番", "施設名", "告示番号", "通番", "施設名", ""],
            ["2025-04-01", "合併", "30606", "30592", "新潟県立新発田病院", "30606", "30592", "新潟県立新発田病院", "注記"],
            ["", "", "02060", "02096", "新潟県立リウマチセンター", "", "", "", ""]]
    mg, corrections = dpc.parse_mergers(rows, ov)
    r = mg[mg["kokuji"] == "02060"].iloc[0]
    assert r["tsuban"] == "02098" and r["tsuban_in_sheet"] == "02096" and r["side"] == "before"
    assert len(corrections) == 1 and len(mg) == 3


def test_parse_counts_from_workbooks(tmp_path):
    from openpyxl import Workbook

    def book(name, rows):
        wb = Workbook()
        ws = wb.active
        for r in rows:
            ws.append(r)
        wb.save(tmp_path / name)
        return tmp_path / name

    hospitals = [("10001", "10001", 1000), ("00002", "00003", 0)]
    exc = book("exc.xlsx", [["告示番号", "通番", "施設名", *[""] * 17, "分析対象数", "分析対象該当率"],
                            ["", "", "", *[""] * 19],
                            *[[k, t, "x", *[0] * 17, n, 0.9] for k, t, n in hospitals]])
    ratios = [0.1, 0.05, 0, 0.2, 0.15, 0.3, 0.1, 0, 0, 0, 0.05, 0, 0, 0, 0, 0.05, 0, 0]
    mdc = book("mdc.xlsx", [["告示番号", "通番", "施設名", "比率", *[""] * 18, "件数"],
                            ["", "", "", *[f"MDC{i:02d}" for i in range(1, 19)], "全体", "全体"],
                            ["10001", "10001", "x", *ratios, 1.0, 1000], ["00002", "00003", "x", *[""] * 20]])
    care = book("care.xlsx", [["告示番号", "通番", "施設名", "件数", *[""] * 6, "割合"],
                              ["", "", "", "総数", "手術、化学療法…のうち", "", "", "", "", "全身麻酔"],
                              ["", "", "", "", "手術有", "化学療法有", "放射線療法有", "救急車搬送有", "いずれか有", ""],
                              ["10001", "10001", "x", 1000, 500, 100, 20, 80, 600, 300], ["00002", "00003", "x", *[""] * 7]])
    los = book("los.xlsx", [["告示番号", "通番", "施設名", "令和5年度", *[""] * 7, "令和6年度", *[""] * 7],
                            ["", "", "", "件数", *[""] * 7, "件数", *[""] * 7], [""] * 19,
                            ["10001", "10001", "x", 950, *[""] * 7, 1000, *[""] * 7], ["00002", "00003", "x", *[""] * 16]])
    out, rep = dpc.parse_counts({"exclusions": exc, "mdc_ratio": mdc, "care": care, "los": los})
    a = out.set_index("kokuji").loc["10001"]
    assert a["discharges"] == 1000 and a["mdc06"] == 300 and a["mdc04"] == 200 and a["surgery"] == 500
    assert a["general_anesthesia"] == 300 and a["discharges_r5"] == 950
    b = out.set_index("kokuji").loc["00002"]
    assert b["discharges"] == 0 and b["mdc06"] == 0 and b["surgery"] == 0  # 件数のない病院は0
    assert rep["mismatch_mdc_ratio_total"] == 0 and rep["mdc_sum_mismatch"] == 0 and rep["blank_where_zero"] == 1


def test_indicator_units():
    mod = _indicator()
    inputs = mod.load_inputs(sample=True)
    pref, notes = mod.compute(inputs["hospitals"], inputs["population"], unit="prefecture")
    # 報告どおり 11,450件、年換算で +300件（04001 の 100件 → 400件）
    assert int(pref["dpc_discharges"].sum()) == 11750 and int(pref["discharges_reported"].sum()) == 11450
    kuma = pref.set_index("area_code").loc["43"]
    assert kuma["r5_panel"] == 4800 + 2000 and kuma["r6_panel"] == 5000 + 800
    assert kuma["change_pct"] == pytest.approx((5800 / 6800 - 1) * 100, abs=0.05)
    assert kuma["hospitals_annualized"] == 1 and kuma["panel_hospitals"] == 2
    assert any("報告どおりは 11,450件" in n for n in notes)
    fac, _ = mod.compute(inputs["hospitals"], inputs["population"], unit="facility")
    assert "43-90004" in set(fac["area_code"]) and "43-90008" not in set(fac["area_code"])  # 0件の病院は出さない
    row = fac.set_index("area_code").loc["43-90001"]
    assert pd.isna(row["mdc15"]) and row["koso_rank"] == 1
    assert fac.set_index("area_code").loc["43-04001", "remarks"] == "提出月数 3 か月を年換算"
    assert fac["pop_total"].isna().all() and fac["dpc_discharges_per_100k"].isna().all()
