"""入院患者の流入率（構想区域、NDB 2024年度）

指標カード: indicators/inpatient_inflow_rate.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
自区域の医療機関に入院した人のうち、ほかの構想区域に住む人の割合。
値は厚生労働省「構想区域の流入率」（地域医療構想の見える化、令和7年度）の「全体の流入率」× 100 で、ここでは計算し直していない。
機能区分ごとの流入率は 100 − 自区域の構成比。相手の区域の扱いと患者調査の割合の付け方は chiiki_od.inpatient_flow.build。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import inpatient_flow

DIRECTION = "inflow"


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {
        "flow": inpatient_flow.load_flow(sample=sample),
        "pairs": inpatient_flow.load_pairs(sample=sample),
        "detail": inpatient_flow.load_detail(sample=sample),
    }


def compute(flow: pd.DataFrame, pairs: pd.DataFrame, detail: pd.DataFrame, unit: str = "koso_kuiki") -> tuple[pd.DataFrame, list[str]]:
    if unit != "koso_kuiki":
        raise ValueError("構想区域の単位だけ（患者数がないので、ほかの単位にはまとめられない）")
    res, notes = inpatient_flow.build(DIRECTION, flow, pairs, detail)
    return res.drop(columns=["pref_code", "pref_name"]), notes
