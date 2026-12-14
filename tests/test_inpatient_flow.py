"""構想区域の流出率・流入率（chiiki_od.inpatient_flow）の読み取りと、2つの指標を合成サンプルで確かめる。"""

from __future__ import annotations

import pandas as pd
import pytest

from chiiki_od import inpatient_flow as fl
from chiiki_od import profile, runner


def _block(code: int, pref: str, name: str, direction: str, overall: float, lists: dict[str, list[tuple]]) -> list[list]:
    """④の帳票1つ分の行（読むのに使う位置だけ本物と同じにした最小の形）。"""
    label = "全体の流出率" if direction == "outflow" else "全体の流入率"
    sheet = "(2)流出率" if direction == "outflow" else "(2)流入率"
    rows = [
        [fl.TITLE, None, None, None, "構成比の説明"],
        ["※注記"],
        ["(1)構想区域の状況"],
        [None, "都道\n府県", "構想\n区域"],
        [None, None, None],
        [],
        [code // 100, pref, name, 1.0],
        [code, None, "（報告率）"],
        [sheet],
        [None, label, None, overall],
        [],
        [],
    ]
    groups = list(lists)
    hdr = [None] * 24
    for gi, g in enumerate(groups):
        hdr[1 + 8 * gi] = g
    rows.append(hdr)
    rows.append([None, "都道府県コード", "都道府県名", "構想区域コード", "構想区域名", None, "流出率"])
    depth = max(len(v) for v in lists.values())
    for r in range(depth):
        row = [None] * 24
        for gi, g in enumerate(groups):
            if r < len(lists[g]):
                pc, pn, kc, kn, share = lists[g][r]
                j = 1 + 8 * gi
                row[j:j + 6] = [pc, pn, kc, kn, None, share]
        rows.append(row)
    return rows


def test_parse_flow_sheet():
    rows = _block(101, "北海道", "南渡島", "outflow", 0.0347, {
        "高度急性期+急性期": [(1, "北海道", 101, "南渡島", 0.9668), (1, "北海道", 104, "札幌", 0.0233)],
        "包括期": [(1, "北海道", 101, "南渡島", 0.9785)],
        "慢性期": [(1, "北海道", 101, "南渡島", 0.9438), (1, "北海道", 104, "札幌", 0.0245), (1, "北海道", 103, "北渡島檜山", 0.0122)],
    }) + _block(102, "北海道", "南檜山", "outflow", 0.5431, {
        "高度急性期+急性期": [(1, "北海道", 101, "南渡島", 0.635), (1, "北海道", 102, "南檜山", 0.3)],
        "包括期": [(1, "北海道", 102, "南檜山", 0.517)],
    })
    main, pairs = fl.parse_flow_sheet(rows, "outflow")
    assert main["koso_kuiki_code"].tolist() == ["0101", "0102"]
    assert main["outflow_total"].tolist() == [0.0347, 0.5431]
    assert main["koso_kuiki_name"].tolist() == ["南渡島", "南檜山"]
    assert len(pairs) == 9
    p = pairs[pairs["koso_kuiki_code"] == "0101"]
    assert p.groupby("function").size().to_dict() == {"acute": 2, "chronic": 3, "houkatsu": 1}
    c = p[p["function"] == "chronic"].sort_values("rank")
    assert c["other_koso_kuiki_code"].tolist() == ["0101", "0104", "0103"] and c["rank"].tolist() == [1, 2, 3]
    assert set(pairs["other_pref_code"]) == {"01"}


def test_parse_flow_sheet_rejects_unknown_function():
    rows = _block(101, "北海道", "南渡島", "outflow", 0.1, {"回復期": [(1, "北海道", 101, "南渡島", 0.9)]})
    with pytest.raises(ValueError, match="回復期"):
        fl.parse_flow_sheet(rows, "outflow")


def test_check_flow():
    main = fl.load_flow(sample=True)
    pairs = fl.load_pairs(sample=True)
    rep = fl.check_flow(main, pairs, {"0101", "0102", "0104", "0201", "0202"})
    assert rep["areas"] == 4 and rep["not_in_reference"] == [] and rep["reference_missing"] == ["0202"]
    assert rep["areas_with_list"]["outflow.chronic"] == 3  # 南檜山の慢性期の流出の表はない
    assert rep["areas_with_self_row"]["outflow.chronic"] == 2  # 札幌の慢性期は自区域の行がない
    assert rep["rates_out_of_range"] == 0 and rep["shares_out_of_range"] == 0


@pytest.mark.parametrize("text,value", [("▲3.5%", 3.5), ("+8.5%", 8.5), ("▲57.2%", 57.2), ("0.0%", 0.0), ("XXX", None), ("-", None)])
def test_parse_pct_text(text, value):
    assert fl.parse_pct_text(text) == value


def test_parse_pct_text_rejects_other():
    with pytest.raises(ValueError):
        fl.parse_pct_text("約3%")


def test_parse_detail_rows():
    rows = [[None]] * 6 + [
        [1, "北海道", "南渡島", 35.9],
        [101, None, "（報告率）", 1] + [None] * 22 + ["⑨推計流出患者割合：▲3.5%", None, None, None, "⑨推計流入患者割合：+8.5%"],
    ]
    rec = fl.parse_detail_rows("101北海道南渡島", rows)
    assert rec["koso_kuiki_code"] == "0101" and rec["koso_kuiki_name"] == "南渡島"
    assert rec["est_outflow_pct"] == 3.5 and rec["est_inflow_pct"] == 8.5 and rec["est_outflow_text"] == "▲3.5%"


def _run(cid):
    mod = runner.load_module(cid)
    res, notes = mod.compute(**mod.load_inputs(sample=True), unit="koso_kuiki")
    return res.set_index("area_code"), notes


def test_outflow_indicator():
    r, notes = _run("inpatient_outflow_rate")
    assert r.loc["0101", "outflow_pct"] == 5.0 and r.loc["0102", "outflow_pct"] == 50.0
    # 機能区分の流出率 = 100 − 自区域の構成比
    assert r.loc["0101", "outflow_acute_pct"] == 5.0 and r.loc["0101", "outflow_acute_self_pct"] == 95.0
    assert r.loc["0102", "outflow_acute_pct"] == 65.0
    # 最大の流出先（自区域以外）。ほかの都道府県なら県名を添える
    assert r.loc["0102", "outflow_acute_top_name"] == "南渡島" and r.loc["0102", "outflow_acute_top_pct"] == 60.0
    assert r.loc["0101", "outflow_chronic_top_name"] == "津軽地域（青森県）"
    # 自区域の行がない（札幌の慢性期）・表がない（南檜山の慢性期）は空欄。相手先が載っていない区域も空欄
    assert pd.isna(r.loc["0104", "outflow_chronic_pct"]) and pd.isna(r.loc["0102", "outflow_chronic_pct"])
    assert pd.isna(r.loc["0104", "outflow_acute_top_name"])
    assert r.loc["0101", "outflow_acute_shown_pct"] == 99.0
    # 患者調査の割合（XXX は空欄）
    assert r.loc["0102", "est_outflow_pct"] == 52.0 and pd.isna(r.loc["0201", "est_outflow_pct"])
    assert list(r.columns[:2]) == ["area_name", "outflow_pct"] and "pref_code" not in r.columns
    assert any("まとめられない" in n for n in notes)


def test_inflow_indicator():
    r, _ = _run("inpatient_inflow_rate")
    assert r.loc["0104", "inflow_pct"] == 20.0
    assert r.loc["0104", "inflow_acute_pct"] == 20.0 and r.loc["0104", "inflow_acute_top_name"] == "南渡島"
    assert r.loc["0201", "inflow_chronic_top_name"] == "南渡島（北海道）"
    assert pd.isna(r.loc["0102", "est_inflow_pct"]) and r.loc["0104", "est_inflow_pct"] == 18.0


def test_indicator_only_koso():
    mod = runner.load_module("inpatient_outflow_rate")
    with pytest.raises(ValueError, match="構想区域の単位だけ"):
        mod.compute(**mod.load_inputs(sample=True), unit="prefecture")


def test_profile_sources_by_unit():
    spec = {"areas_from": "a", "blocks": [{"id": "b", "items": [
        {"key": "x", "source": "flow", "measure": "v", "units": ["koso_kuiki"]},
        {"key": "y", "source": "other", "measure": "w"},
    ]}]}
    assert profile.sources(spec) == ["a", "flow", "other"]
    assert profile.sources(spec, "koso_kuiki") == ["a", "flow", "other"]
    assert profile.sources(spec, "prefecture") == ["a", "other"]
