"""汎用の読み込み（1行見出しの表）で足りないデータの専用パーサー。

datasets/<id>.yaml に `parser: <名前>` と書くと、変換時にここの関数が呼ばれる。
関数は (DataFrame, report) または (DataFrame, report, extras) を返す。
extras の各表は data/processed/<output>__<名前>.parquet に、"__codebook__" は codebooks/<id>.csv に保存する。DataFrame の列は datasets/<id>.yaml の columns の name に合わせる。
"""

from __future__ import annotations


def parse_population_jumin_age(ds: dict):
    """住民基本台帳 年齢階級別人口（市区町村別）。詳細は chiiki_od.jumin。"""
    from .jumin import parse_dataset

    return parse_dataset(ds)


def parse_bed_function_report(ds: dict):
    from .bfr import parse_dataset

    return parse_dataset(ds)


def parse_medical_facility_survey(ds: dict):
    """医療施設調査 二次医療圏・市区町村編（市区町村別の施設数・病床数）。詳細は chiiki_od.iryo_shisetsu。"""
    from .iryo_shisetsu import parse_dataset

    return parse_dataset(ds)


def parse_kouseikyoku(ds: dict):
    """地方厚生局の届出受理医療機関名簿（施設基準の届出）。詳細は chiiki_od.kouseikyoku。"""
    from .kouseikyoku import parse_dataset

    return parse_dataset(ds)


def parse_seishin630_facility(ds: dict):
    """精神保健福祉資料（630調査）医療機関票 施設概要（都道府県・政令市別の集計表）。詳細は chiiki_od.seishin630。"""
    from .seishin630 import parse_dataset

    return parse_dataset(ds)


def parse_patient_survey(ds: dict):
    """患者調査 都道府県編 受療率（性・年齢階級×傷病大分類）。詳細は chiiki_od.demand。"""
    from .demand import parse_patient_survey

    return parse_patient_survey(ds)


def parse_ltc_recipients(ds: dict):
    """介護給付費等実態統計 月報第3表（受給者数，性・年齢階級別）。詳細は chiiki_od.demand。"""
    from .demand import parse_ltc_recipients

    return parse_ltc_recipients(ds)


def parse_municipal_base(ds: dict):
    """統計でみる市区町村のすがた B 自然環境（総面積・可住地面積）。詳細は chiiki_od.demand。"""
    from .demand import parse_municipal_base

    return parse_municipal_base(ds)


def parse_ipss_projection(ds: dict):
    """社人研 日本の地域別将来推計人口（男女・5歳階級別）。詳細は chiiki_od.demand。"""
    from .demand import parse_ipss_projection

    return parse_ipss_projection(ds)


def parse_census_small_area(ds: dict):
    """国勢調査 小地域集計（町丁・字等別、都道府県ごとの CSV）。詳細は chiiki_od.census_small_area。"""
    from .census_small_area import parse_dataset

    return parse_dataset(ds)


def parse_census_boundary(ds: dict):
    """国勢調査 小地域の境界データ（e-Stat、都道府県ごとの Shapefile の ZIP）。詳細は chiiki_od.small_area_map。"""
    from .small_area_map import parse_boundary_dataset

    return parse_boundary_dataset(ds)


def parse_ksj_rail(ds: dict):
    """国土数値情報 鉄道データ（N02）の駅。詳細は chiiki_od.transit。"""
    from .transit import parse_rail_dataset

    return parse_rail_dataset(ds)


def parse_ksj_bus(ds: dict):
    """国土数値情報 バス停留所（P11）。詳細は chiiki_od.transit。"""
    from .transit import parse_bus_dataset

    return parse_bus_dataset(ds)


def parse_census_basic_unit(ds: dict):
    """国勢調査 基本単位区の境界データ（e-Stat、市区町村ごとの Shapefile の ZIP）。詳細は chiiki_od.transit。"""
    from .transit import parse_basic_unit_dataset

    return parse_basic_unit_dataset(ds)


def parse_ksj_mesh500(ds: dict):
    """国土数値情報 500mメッシュ別将来推計人口（都道府県ごとの GeoJSON の ZIP）。詳細は chiiki_od.transit。"""
    from .transit import parse_mesh500_dataset

    return parse_mesh500_dataset(ds)


def parse_ksj_roads(ds: dict):
    """国土数値情報 道路データ（N13、1次メッシュごとの Shapefile の ZIP）。詳細は chiiki_od.drive_time。"""
    from .drive_time import parse_roads_dataset

    return parse_roads_dataset(ds)


def parse_ksj_highways(ds: dict):
    """国土数値情報 高速道路時系列データ（N06）。詳細は chiiki_od.drive_time。"""
    from .drive_time import parse_highways_dataset

    return parse_highways_dataset(ds)


def parse_iryo_joho_hospital(ds: dict):
    """医療情報ネットのオープンデータ 病院（施設票）。詳細は chiiki_od.drive_time。"""
    from .drive_time import parse_hospital_dataset

    return parse_hospital_dataset(ds)


def parse_dpc(ds: dict):
    """DPC「退院患者調査」の結果報告（施設概要表と医療機関別の表）。詳細は chiiki_od.dpc。"""
    from .dpc import parse_dataset

    return parse_dataset(ds)


def parse_homecare(ds: dict):
    """在宅医療にかかる地域別データ集（市区町村別、年ごとのシート）。詳細は chiiki_od.homecare。"""
    from .homecare import parse_dataset

    return parse_dataset(ds)


def parse_commute(ds: dict):
    """国勢調査 従業地・通学地集計 第18表（利用交通手段別 通勤者・通学者数）。詳細は chiiki_od.commute。"""
    from .commute import parse_dataset

    return parse_dataset(ds)


def parse_doctor_survey(ds: dict):
    """医師・歯科医師・薬剤師統計（医師）第22表・第25表（二次医療圏・市区町村別）。詳細は chiiki_od.doctor。"""
    from .doctor import parse_dataset

    return parse_dataset(ds)


def parse_dentist_survey(ds: dict):
    """医師・歯科医師・薬剤師統計（歯科医師）第22表（二次医療圏・市区町村別）。詳細は chiiki_od.doctor。"""
    from .doctor import parse_work_dataset

    return parse_work_dataset(ds, "dentist")


def parse_pharmacist_survey(ds: dict):
    """医師・歯科医師・薬剤師統計（薬剤師）第14表（二次医療圏・市区町村別）。詳細は chiiki_od.doctor。"""
    from .doctor import parse_work_dataset

    return parse_work_dataset(ds, "pharmacist")


def parse_inpatient_flow(ds: dict):
    """構想区域の流出率及び流入率（地域医療構想の見える化、NDB）。詳細は chiiki_od.inpatient_flow。"""
    from .inpatient_flow import parse_flow_dataset

    return parse_flow_dataset(ds)


def parse_koso_detail(ds: dict):
    """構想区域別の病床数・診療実績等の推計流出・流入患者割合（患者調査）。詳細は chiiki_od.inpatient_flow。"""
    from .inpatient_flow import parse_detail_dataset

    return parse_detail_dataset(ds)


PARSERS = {
    "population_jumin_age": parse_population_jumin_age,
    "bed_function_report": parse_bed_function_report,
    "medical_facility_survey": parse_medical_facility_survey,
    "kouseikyoku": parse_kouseikyoku,
    "seishin630_facility": parse_seishin630_facility,
    "patient_survey": parse_patient_survey,
    "ltc_recipients": parse_ltc_recipients,
    "municipal_base": parse_municipal_base,
    "ipss_projection": parse_ipss_projection,
    "census_small_area": parse_census_small_area,
    "census_boundary": parse_census_boundary,
    "ksj_rail": parse_ksj_rail,
    "ksj_bus": parse_ksj_bus,
    "census_basic_unit": parse_census_basic_unit,
    "ksj_mesh500": parse_ksj_mesh500,
    "ksj_roads": parse_ksj_roads,
    "ksj_highways": parse_ksj_highways,
    "iryo_joho_hospital": parse_iryo_joho_hospital,
    "dpc": parse_dpc,
    "homecare": parse_homecare,
    "commute": parse_commute,
    "doctor_survey": parse_doctor_survey,
    "dentist_survey": parse_dentist_survey,
    "pharmacist_survey": parse_pharmacist_survey,
    "inpatient_flow": parse_inpatient_flow,
    "koso_detail": parse_koso_detail,
}
