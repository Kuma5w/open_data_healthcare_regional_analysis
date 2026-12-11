"""病床稼働率（機能区分別、病床機能報告・令和7年度）

指標カード: indicators/bed_occupancy.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
在棟患者延べ数 ÷（許可病床数 × 365日）× 100。集計は chiiki_od.bfr.occupancy_by_function による。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import inputs
from chiiki_od.bfr import OCCUPANCY_GROUPS, occupancy_by_function


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"wards": inputs.bfr_wards(sample=sample)}


def compute(wards: pd.DataFrame, unit: str = "koso_kuiki") -> tuple[pd.DataFrame, list[str]]:
    t, notes = occupancy_by_function(wards, unit)
    words = {"acute_all": "高度急性期・急性期", "high_acute": "高度急性期", "acute": "急性期", "recovery": "回復期", "chronic": "慢性期"}
    tot = t[[c for g in OCCUPANCY_GROUPS for c in (f"patient_days_{g}", f"bed_days_{g}")]].sum()
    notes.append("全国：" + "、".join(
        f"{words[g]} {tot[f'patient_days_{g}'] / tot[f'bed_days_{g}'] * 100:.1f}％" for g in OCCUPANCY_GROUPS))
    return t, notes
