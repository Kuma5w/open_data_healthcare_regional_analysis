"""65歳以上人口1万人あたり訪問介護事業所数

指標カード: indicators/homecare_offices_per_65plus.yaml
意図・分母を選んだ理由・注意点はカードに書く。このファイルには計算だけを書く。
数え方（重複の除き方、政令市のまとめ方、人口の扱い）は chiiki_od.kaigo と chiiki_od.areas の共通処理による
（ほかの介護サービスの指標と同じ。v0.2.1 まではこのファイルに同じ処理を書いていた）。
年齢調整・2040年の需要あたり・可住地面積あたりの列は chiiki_od.demand.add_measures による（docs/datasets/demand_adjustment.md）。
"""

from __future__ import annotations

import pandas as pd

from chiiki_od import demand, kaigo

SERVICES = ["110"]


def load_inputs(sample: bool = False) -> dict[str, pd.DataFrame]:
    if sample:
        # 訪問介護の合成サンプルは専用のファイル（重複・検査数字の誤り・都道府県コードの行を含む）
        from chiiki_od import paths
        from chiiki_od.convert import read_with_spec

        offices = read_with_spec("kaigo_jigyosho_110", paths.FIXTURES / "kaigo_jigyosho_110_sample.csv")
        offices = offices.assign(service_code="110")
    else:
        offices = kaigo.load_offices(SERVICES)
    return {
        "offices": offices,
        "population": kaigo.load_population(sample=sample),
        **demand.load_inputs(kaigo.POPULATION, sample=sample),
    }


def compute(
    offices: pd.DataFrame,
    population: pd.DataFrame,
    ward_level: bool = False,
    unit: str = "municipality",
    **demand_tables: pd.DataFrame,
) -> tuple[pd.DataFrame, list[str]]:
    res, notes = kaigo.offices_per_population(
        offices, population, "offices_per_10k_65plus", ward_level=ward_level, unit=unit
    )
    res, more = demand.add_measures(
        res, unit, population, "pop_65plus", "offices", 10_000, 3, "ltc", demand_tables, "offices", min_age=65,
        ward_level=ward_level,
    )
    return res, notes + more
