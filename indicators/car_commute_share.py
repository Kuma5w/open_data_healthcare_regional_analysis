"""通勤・通学に自家用車を使う人の割合（15歳以上、常住地による）

指標カード: indicators/car_commute_share.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
分子・分母とも令和2年国勢調査 従業地・通学地集計 第18表（chiiki_od.commute）の市区町村（政令市は区）の行。
自家用車を使う通勤者・通学者 ÷（通勤者・通学者 − 利用交通手段「不詳」）× 100。
市区町村・二次医療圏・構想区域・都道府県へのまとめ方は chiiki_od.areas の共通処理による。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import areas, commute

NUM, DEN, VALUE = "car", "answered", "car_share_pct"
UNKNOWN = "unknown_pct"
OTHERS = {"rail": "rail_share_pct", "bus": "bus_share_pct", "bicycle": "bicycle_share_pct", "walk_only": "walk_only_share_pct"}


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"commute": commute.load(sample=sample)}


def _units(df: pd.DataFrame) -> pd.DataFrame:
    """足し上げられる行（市町村・特別区と政令市の区）。分母の列は人口の表と同じ形にする。"""
    d = df[df["level"].isin(["municipality", "ward"])].copy()
    d["answered"] = d["res_total"] - d["res_unknown"]
    d["sex"] = "total"
    return d


def compute(commute: pd.DataFrame, unit: str = "koso_kuiki", ward_level: bool = False) -> tuple[pd.DataFrame, list[str]]:
    d = _units(commute)
    num = d.rename(columns={"municipality_code": "code5", "res_car": NUM})[["code5", NUM]]
    res, notes = areas.rate_by_unit(num, d, [NUM], DEN, VALUE, 100, 1, unit, ward_level=ward_level)
    # ほかの手段の割合（分母は同じ）と、利用交通手段「不詳」の割合（分母は不詳を含む通勤者・通学者）
    for mode, col in OTHERS.items():
        o = d.rename(columns={"municipality_code": "code5"})[["code5", f"res_{mode}"]]
        r, _ = areas.rate_by_unit(o, d, [f"res_{mode}"], DEN, col, 100, 1, unit, ward_level=ward_level)
        res = res.merge(r[["area_code", col]], on="area_code", how="left", validate="one_to_one")
    u = d.rename(columns={"municipality_code": "code5"})[["code5", "res_unknown"]]
    r, _ = areas.rate_by_unit(u, d, ["res_unknown"], "res_total", UNKNOWN, 100, 1, unit, ward_level=ward_level)
    res = res.merge(r[["area_code", "res_unknown", "res_total", UNKNOWN]], on="area_code", how="left", validate="one_to_one")
    nat = commute[commute["level"] == "national"].iloc[0]
    notes.append(
        f"全国：自家用車 {int(nat['res_car']):,}人 ÷ 利用交通手段の分かる通勤者・通学者 {int(nat['res_total'] - nat['res_unknown']):,}人"
        f"（不詳 {int(nat['res_unknown']):,}人を除く）。令和2年10月1日、15歳以上、常住地による"
    )
    return res, notes
