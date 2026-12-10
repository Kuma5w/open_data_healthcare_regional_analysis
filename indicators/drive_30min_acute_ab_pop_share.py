"""急性期の病院（急性期病院A・Bの目安）まで自動車で30分以内に住む人口の割合

指標カード: indicators/drive_30min_acute_ab_pop_share.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。

500mメッシュ × 市区町村ごとの「時間内に届く割合」と人口は chiiki-od drive-time が作る data/processed/drive_time.parquet
（chiiki_od.drive_time の説明を参照）。「いちばん近い病院までの時間」だけを、病院の側から1回の探索でまとめて求めている。
ここでは、割合 × 人口を市区町村（政令市は区）ごとに足し、市区町村の人口を令和7年国勢調査（2025年）と社人研の推計（2040年）に合わせてから、
市区町村・二次医療圏・構想区域・都道府県へまとめる（drive_time.pop_share）。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import drive_time

TARGET = "ab"  # 急性期病院A・Bの目安の病院
LIMIT = 30  # 分


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    return {"table": drive_time.load_table(sample=sample), "control": drive_time.load_control(sample=sample)}


def compute(
    table: pd.DataFrame, control: pd.DataFrame, unit: str | None = "koso_kuiki", ward_level: bool = False
) -> tuple[pd.DataFrame, list[str]]:
    """いちばん近い急性期病院A・Bの目安の病院まで自動車で30分以内に住む人口 ÷ 人口 × 100（％）。列は chiiki_od.drive_time.pop_share を参照。"""
    return drive_time.pop_share(table, control, TARGET, LIMIT, unit or "koso_kuiki", ward_level)
