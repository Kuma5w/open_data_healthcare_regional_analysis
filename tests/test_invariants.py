"""入力の並びや地域のまとめ方を変えても変わらないはずのこと（外部のコードレビュー 2026-12 の指摘から）。

- 旧市区町村コード（浜松市の旧7区、市制施行前の町）は、件数の側も人口の側と同じ対応表でいまのコードにまとめる
- 入力の行の順番を入れ替えても、結果と注記は同じ
- 市区町村ごとの件数の合計と、都道府県・構想区域・二次医療圏ごとの件数の合計は同じ（対応表にない行を除く）
"""

import pandas as pd
import pytest

from chiiki_od import areas, bfr, demand, kaigo, runner

# 浜松市（22130）のいまの3区と、合併のない静岡県内の市、那珂川市（旧 40305 那珂川町）
POP = pd.DataFrame(
    {
        "municipality_code": ["22138", "22139", "22140", "22203", "40231"],
        "municipality_name": ["浜松市中央区", "浜松市浜名区", "浜松市天竜区", "沼津市", "那珂川市"],
        "level": ["ward", "ward", "ward", "municipality", "municipality"],
        "sex": ["total"] * 5,
        "pop": [600, 150, 30, 190, 50],
    }
)
# 件数の側は、旧コードが残っている（旧中区 22131・旧北区 22135・旧那珂川町 40305）
COUNTS = pd.DataFrame({"code5": ["22131", "22135", "22138", "22203", "40305"], "n": [3, 2, 1, 4, 5]})


def _rate(counts, **kw):
    return areas.rate_by_municipality(counts, POP, ["n"], "pop", "rate", 1000, 1, **kw)


def test_old_codes_in_counts_are_mapped_like_population():
    res, notes = _rate(COUNTS)
    d = res.set_index("municipality_code5")["n"].to_dict()
    assert d == {"22130": 6, "22203": 4, "40231": 5}  # 旧那珂川町の5件が落ちない
    assert any("古い市区町村コード 3 件" in n for n in notes)
    assert not any("人口の表にない" in n for n in notes)


def test_old_ward_codes_are_mapped_at_ward_level():
    res, notes = _rate(COUNTS, ward_level=True)
    d = res.set_index("municipality_code5")["n"].to_dict()
    # 旧中区 → 中央区（3＋1）、旧北区 → 浜名区（2）。読み替えないと、区のままでは人口と結びつかずに落ちる
    assert d == {"22138": 4, "22139": 2, "22140": 0, "22203": 4, "40231": 5}
    assert int(res["n"].sum()) == int(COUNTS["n"].sum())
    assert not any("人口の表にない" in n for n in notes)


@pytest.mark.parametrize("ward_level", [False, True])
def test_row_order_does_not_change_rates(ward_level):
    a, na = _rate(COUNTS, ward_level=ward_level)
    b, nb = _rate(COUNTS.sample(frac=1, random_state=7), ward_level=ward_level)
    pd.testing.assert_frame_equal(a, b)
    assert na == nb


@pytest.mark.parametrize("unit", ["prefecture", "koso_kuiki", "secondary_medical_area"])
def test_unit_totals_match_municipality_totals(unit):
    """市区町村の合計と上の単位の合計が同じ（旧コードの読み替えが片方だけ、ということがない）。"""
    c = COUNTS.rename(columns={"code5": "municipality_code"})
    muni, _ = _rate(COUNTS)
    up, notes = areas.to_unit(c, ["n"], unit)
    assert int(up["n"].sum()) == int(muni["n"].sum()) == int(COUNTS["n"].sum()), notes


def _offices(rows):
    return pd.DataFrame(rows, columns=["service_code", "office_number", "municipality_code"])


def test_duplicate_offices_do_not_depend_on_row_order():
    # 同じサービス・同じ事業所番号で、市区町村コードが違う行（本体とサテライトが別の市にある例）
    o = _offices([["110", "4370000001", "43202"], ["110", "4370000001", "43203"], ["110", "4370000002", "43203"],
                  ["110", "4370000002", "43203"], ["110", "4370000003", "43202"]])
    a, na = kaigo.count_offices(o)
    b, nb = kaigo.count_offices(o.iloc[::-1].reset_index(drop=True))
    pd.testing.assert_frame_equal(a.sort_values("code5").reset_index(drop=True), b.sort_values("code5").reset_index(drop=True))
    assert na == nb
    assert a.set_index("code5")["offices"].to_dict() == {"43202": 2, "43203": 1}  # コードの小さい市区町村で数える
    assert any("市区町村コードが行によって違う事業所 1 件" in n for n in na)


def test_same_municipality_duplicates_add_no_extra_note():
    o = _offices([["110", "4370000002", "43203"], ["110", "4370000002", "43203"]])
    res, notes = kaigo.count_offices(o)
    assert res["offices"].sum() == 1 and not any("行によって違う" in n for n in notes)


def test_sample_indicator_is_stable_under_row_shuffle():
    """見本指標（訪問介護）を合成サンプルで：入力の行を入れ替えても結果と注記が同じ。"""
    mod = runner.load_module("homecare_offices_per_65plus")
    inputs = mod.load_inputs(sample=True)
    a, na = mod.compute(**inputs)
    shuffled = {k: v.sample(frac=1, random_state=11).reset_index(drop=True) if isinstance(v, pd.DataFrame) else v for k, v in inputs.items()}
    b, nb = mod.compute(**shuffled)
    pd.testing.assert_frame_equal(a, b)
    assert sorted(na) == sorted(nb)


def test_bed_function_municipality_unit_maps_old_codes():
    w = pd.DataFrame({"municipality_code": ["40305", "40231", "22131"], "municipality_name": ["那珂川町", "那珂川市", "浜松市中区"]})
    out, name_of, notes = bfr._ward_areas(w, "municipality")
    assert out["area_code"].tolist() == ["40231", "40231", "22130"]
    assert name_of("40231") == "那珂川市" and name_of("22130") == "浜松市"
    assert any("古い市区町村コード 2 件" in n for n in notes)


def test_age_adjustment_accepts_old_codes_in_population():
    """年齢調整：人口の表が旧コード（40305 那珂川町）でも、いまのコード（40231）で渡したときと同じ需要人口になる。"""
    tables = demand.load_inputs("population_jumin_r8", sample=True)
    pa = tables["pop_age"]
    swap = lambda df, to: df.assign(municipality_code=df["municipality_code"].replace({"43203": to}))  # noqa: E731
    units = pa[pa["level"].isin(["municipality", "ward"])]
    total = units.groupby(["municipality_code", "level"], as_index=False)["pop_total"].sum().assign(sex="total")
    res = pd.DataFrame({"area_code": ["40"], "n": [10], "pop_total": [float(total.loc[total["municipality_code"] == "43203", "pop_total"].iloc[0])]})

    def run(to):
        return demand.add_measures(res, "prefecture", swap(total, to), "pop_total", "n", 100_000, 1, "inpatient",
                                   {**tables, "pop_age": swap(pa, to)}, "x")

    a, na = run("40231")
    b, nb = run("40305")
    assert pd.notna(a["pop_adj"].iloc[0]) and a["pop_adj"].tolist() == b["pop_adj"].tolist()
    assert a["x_adj"].tolist() == b["x_adj"].tolist()
    assert any("古い市区町村コード" in n for n in nb) and not any("古い市区町村コード" in n for n in na)


def _ward(code5, koso, days, general, function="急性期"):
    return {"municipality_code": code5, "municipality_name": "x", "koso_kuiki_code": koso, "koso_kuiki_name": "k",
            "secondary_area_code": "0000", "secondary_area_name": "s", "w016": function, "w019": general, "w023": 0, "w111": days}


def test_occupancy_exclusions_are_reported_by_reason():
    """稼働率で除く病棟：延べ数なし・許可病床が0・150％超を、別々の注記で数える。"""
    ref = areas.koso_reference().iloc[0]
    code, koso = ref["municipality_code5"], ref["koso_kuiki_code"]
    wards = pd.DataFrame([
        _ward(code, koso, 10 * 365 * 0.8, 10),   # 稼働率 80％（残る）
        _ward(code, koso, 0, 10),                # 延べ数が0
        _ward(code, koso, 500, 0),               # 延べ数はあるが許可病床が0
        _ward(code, koso, 10 * 365 * 2, 10),     # 200％
    ])
    t, notes = bfr.occupancy_by_function(wards, "koso_kuiki")
    joined = " ".join(notes)
    assert "在棟患者延べ数が0か欠損の病棟 1 件" in joined
    assert "許可病床数が0の病棟 1 件（延べ 500 人日）" in joined
    assert "150％を超える病棟 1 件（許可病床 10 床）" in joined
    assert t["wards_excluded"].tolist() == [3] and t["occupancy_acute_pct"].tolist() == [80.0]


def test_reported_area_differing_from_location_is_counted():
    ref = areas.koso_reference().drop_duplicates("koso_kuiki_code")
    a, b = ref.iloc[0], ref.iloc[1]
    code5 = pd.Series([a["municipality_code5"], a["municipality_code5"], b["municipality_code5"]])
    reported = pd.Series([a["koso_kuiki_code"], b["koso_kuiki_code"], b["koso_kuiki_code"]])
    assert areas.reported_area_mismatch(code5, reported, "koso_kuiki") == 1
    assert areas.reported_area_mismatch(code5, pd.Series([a["koso_kuiki_code"], a["koso_kuiki_code"], b["koso_kuiki_code"]]), "koso_kuiki") == 0
    wards = pd.DataFrame([_ward(a["municipality_code5"], b["koso_kuiki_code"], 10 * 365 * 0.5, 10)])
    t, notes = bfr.occupancy_by_function(wards, "koso_kuiki")
    assert any("所在地の市区町村から引いた構想区域と違う病棟 1 件" in n and "所在地の構想区域で集計した" in n for n in notes)
    # 食い違う病棟は、所在地の構想区域で数える（地域名も所在地の区域の名前）
    assert list(t["area_code"]) == [a["koso_kuiki_code"]] and list(t["area_name"]) == [a["koso_kuiki_name"]]
    # 病床数も同じ決まり：報告と所在地が合う病棟と合わせて、所在地の区域に入る
    both = pd.DataFrame([_ward(a["municipality_code5"], b["koso_kuiki_code"], 0, 10), _ward(a["municipality_code5"], a["koso_kuiki_code"], 0, 20),
                         _ward(b["municipality_code5"], b["koso_kuiki_code"], 0, 40)])
    beds, _ = bfr.beds_by_function(both, "koso_kuiki")
    assert dict(zip(beds["area_code"], beds["beds_acute"], strict=True)) == {a["koso_kuiki_code"]: 30, b["koso_kuiki_code"]: 40}


def test_630_cards_use_the_population_the_code_uses():
    """630調査の人口あたりの指標：カードに書いた分母のデータセットと、計算に使う人口が同じ。"""
    from chiiki_od import seishin630, specs

    cards = [specs.load_card(p.stem) for p in specs.card_files()]
    used = [c for c in cards if str((c.get("numerator") or {}).get("dataset", "")).startswith("mental_health_630")
            and "jumin" in str((c.get("denominator") or {}).get("dataset", ""))]
    assert len(used) == 10
    assert {c["denominator"]["dataset"] for c in used} == {seishin630.POPULATION}
