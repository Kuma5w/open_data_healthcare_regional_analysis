"""DPC退院患者数（分析対象、年換算、人口10万人あたり）と MDC別・手術などの件数、令和5年度からの増減

指標カード: indicators/dpc_discharges_per_100k.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
病院の表（合併のまとまり・年換算・令和5年度とのつなぎ）は chiiki_od.dpc、地域へのまとめ方と集まり方の列は chiiki_od.acute_care による。
DPC退院患者数（年換算）÷ 人口 × 10万。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import acute_care, areas, dpc

VALUE = "dpc_discharges_per_100k"
CARE = ["surgery", "general_anesthesia", "chemotherapy", "radiotherapy", "ambulance"]
# 先頭が分子（年換算の件数）
COUNTS = ["dpc_discharges", "discharges_reported", *dpc.MDC, *CARE, "r6_panel", "r5_panel",
          "hospitals_annualized", "panel_hospitals"]


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    hospitals, notes = dpc.load_hospitals(sample=sample)
    hospitals.attrs["notes"] = notes
    return {"hospitals": hospitals, "population": acute_care.load_population(sample=sample)}


def _prepare(e: pd.DataFrame) -> pd.DataFrame:
    h = e.copy()
    h["dpc_discharges"] = h["discharges"]
    h["r6_panel"] = h["discharges"].where(h["in_panel"], 0)
    h["r5_panel"] = h["dpc_discharges_r5"].where(h["in_panel"], 0).fillna(0)
    h["hospitals_annualized"] = h["annualized"].astype(int)
    h["panel_hospitals"] = h["in_panel"].astype(int)
    return h


def _shares(res: pd.DataFrame) -> pd.DataFrame:
    res["surgery_share_pct"] = acute_care.ratio(res, "surgery", "dpc_discharges", 100, 1)
    v6, v5 = res["r6_panel"].astype("Float64"), res["r5_panel"].astype("Float64")
    res["change_pct"] = ((v6 / v5.where(v5 > 0) - 1) * 100).round(1)
    return res


def _facility(h: pd.DataFrame) -> pd.DataFrame:
    ref = areas.koso_reference().set_index("municipality_code5")
    t = h.copy()
    t["area_code"] = t["pref_code"] + "-" + t["kokuji"]
    t["area_name"] = t["facility_name"]
    for col in ("secondary_area_name", "koso_kuiki_code", "koso_kuiki_name", "municipality_name"):
        t[col] = t["code5"].map(ref[col])
    v = t["dpc_discharges"].astype("Float64")
    tot = v.fillna(0).groupby(t["koso_kuiki_code"]).transform("sum")
    t["koso_share_pct"] = (v / tot.where(tot > 0) * 100).round(1)
    t["koso_rank"] = v.where(v > 0).groupby(t["koso_kuiki_code"]).rank(method="min", ascending=False).astype("Int64")
    t[dpc.MDC] = dpc.masked_mdc(t)
    t["r6_panel"] = t["r6_panel"].where(t["in_panel"])
    t["r5_panel"] = t["r5_panel"].where(t["in_panel"])
    t["remarks"] = t["change"]
    t.loc[t["annualized"], "remarks"] = "提出月数 " + t["months"].astype(str) + " か月を年換算"
    t["pop_total"] = pd.array([pd.NA] * len(t), dtype="Int64")
    t[VALUE] = pd.array([pd.NA] * len(t), dtype="Float64")
    return t[t["dpc_discharges"] > 0]


def compute(
    hospitals: pd.DataFrame, population: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False
) -> tuple[pd.DataFrame, list[str]]:
    h = _prepare(hospitals)
    notes = list(hospitals.attrs.get("notes", []))
    if unit == "facility":
        t = _shares(_facility(h))
        cols = ["area_code", "area_name", "kokuji", "tsuban", "hospital_type", "secondary_area_name", "koso_kuiki_name",
                "municipality_name", "koso_rank", "koso_share_pct", "months", "per_month", "remarks", *COUNTS[:-2],
                "surgery_share_pct", "change_pct", "pop_total", VALUE]
        t = t[cols].sort_values("area_code").reset_index(drop=True)
        for c in COUNTS[:-2]:
            t[c] = t[c].astype("Float64").round().astype("Int64")
        notes = [f"件数のある病院 {len(t):,}（分析対象の退院患者が0の病院は出さない）。区域の中の割合と順位は、所在地の市区町村の構想区域で比べたもの",
                 f"MDC別の件数は、年換算の前の件数が{dpc.MASK_BELOW}件未満なら「{dpc.MASK_BELOW}未満」（CSV では空欄。公表の MDC別件数の表の公表条件にそろえた）", *notes]
        return t, notes
    res, n = acute_care.region_table(h, population, COUNTS, VALUE, unit, ward_level)
    res = _shares(res)
    tot = res[["dpc_discharges", "discharges_reported", "surgery", "r6_panel", "r5_panel"]].sum()
    notes = [*n, *notes,
             f"全国の分析対象の退院患者 {int(tot['dpc_discharges']):,}件（年換算。報告どおりは {int(tot['discharges_reported']):,}件）、"
             f"手術ありの割合 {tot['surgery'] / tot['dpc_discharges'] * 100:.1f}％",
             f"増減を比べる病院どうしで、令和5年度 {int(tot['r5_panel']):,}件 → 令和6年度 {int(tot['r6_panel']):,}件"
             f"（{(tot['r6_panel'] / tot['r5_panel'] - 1) * 100:+.1f}％、どちらも年換算）"]
    return res, notes
