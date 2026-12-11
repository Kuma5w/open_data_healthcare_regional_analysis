"""医師・歯科医師・薬剤師統計（chiiki_od.doctor）の読み取りと、医師の指標を合成サンプルで確かめる。"""

from __future__ import annotations

import pandas as pd
import pytest

from chiiki_od import doctor, runner


def _write(path, lines):
    path.write_bytes("\n".join(lines).encode("cp932"))


def test_parse_table25(tmp_path):
    depts = list(doctor.DEPTS)  # 総数・内科・…（本物と同じ見出し）
    zeros = ["-"] * (len(depts) - 3)
    p = tmp_path / "t25.csv"
    _write(p, [
        "令和６年,医師・歯科医師・薬剤師統計,令和６（2024）年12月31日現在,人",
        "　,医師　第２５表　医療施設従事医師数，主たる従業地による二次医療圏、市区町村、主たる診療科別",
        "注：複数の診療科に従事している場合の主として従事する診療科と、１診療科のみに従事している場合の診療科である。",
        "," + ",".join(depts),
        "01北海道,13,10,3," + ",".join(zeros),
        "0104札幌,13,10,3," + ",".join(zeros),
        "01101中央区,12,9,3," + ",".join(zeros),
        "01102北区,1,1,-," + ",".join(zeros),
    ])
    df = doctor.parse_table25(p)
    assert df["area_code"].tolist() == ["01", "0104", "01101", "01102"]
    assert df["level"].tolist() == ["prefecture", "secondary", "ward", "ward"]
    assert pd.isna(df.loc[0, "secondary_area_code"]) and df["secondary_area_code"].tolist()[1:] == ["0104"] * 3
    assert df.loc[3, "dept_respiratory"] == 0  # 「-」は0人
    assert df.loc[2, "dept_total"] == 12 and df.loc[2, "dept_internal"] == 9
    assert doctor.check_sums(df, ["dept_total", "dept_internal"]) == {"prefecture": 0, "secondary": 0}
    df.loc[0, "dept_total"] = 14
    assert doctor.check_sums(df, ["dept_total"])["prefecture"] == 1


def test_parse_table22_multirow_header(tmp_path):
    heads = [list(k.split("/")) for k in doctor.WORK]
    depth = max(len(h) for h in heads)
    rows = []
    for d in range(depth):
        rows.append("," + ",".join(h[d] if d < len(h) else h[-1] for h in heads))
    p = tmp_path / "t22.csv"
    _write(p, ["令和６年,医師・歯科医師・薬剤師統計,令和６（2024）年12月31日現在,人", "　,医師　第２２表", *rows,
               "43熊本県," + ",".join(["5"] + ["-"] * (len(heads) - 1)),
               "4308八代," + ",".join(["5"] + ["-"] * (len(heads) - 1)),
               "43202八代市," + ",".join(["5"] + ["-"] * (len(heads) - 1))])
    df = doctor.parse_table22(p)
    assert list(df.columns[5:]) == list(doctor.WORK.values())
    assert df.loc[2, "doctors"] == 5 and df.loc[2, "level"] == "municipality"


def test_parse_rejects_unknown_department(tmp_path):
    p = tmp_path / "t25.csv"
    _write(p, ["令和６年", "　,医師　第２５表", ",総数,新しい科", "01北海道,1,1"])
    with pytest.raises(ValueError, match="新しい科"):
        doctor.parse_table25(p)


def _run(cid, unit):
    mod = runner.load_module(cid)
    return mod, mod.compute(**mod.load_inputs(sample=True), unit=unit)


@pytest.mark.parametrize("unit", ["koso_kuiki", "secondary_medical_area", "municipality", "prefecture"])
def test_physicians_keep_total(unit):
    mod, (res, notes) = _run("physicians_per_100k", unit)
    data = doctor.load(sample=True)
    units = data[data["level"].isin(doctor.UNITS)]
    assert res["med"].sum() == units["med"].sum() == 1035
    assert res["dept_internal"].sum() == units["dept_internal"].sum()
    assert (res["hosp"] + res["clinic"] == res["med"]).all()
    assert any("主たる従業地による" in n for n in notes)


def test_physicians_rates_and_city():
    _, (k, _) = _run("physicians_per_100k", "koso_kuiki")
    r = k.set_index("area_code")
    # 札幌の区（中央区 450、北区 200）を、区の人口 15,000＋20,000 で割る
    assert r.loc["0104", "med"] == 650 and r.loc["0104", "pop_total"] == 35000
    assert r.loc["0104", "physicians_per_100k"] == pytest.approx(650 / 35000 * 1e5, abs=0.05)
    _, (m, _) = _run("physicians_per_100k", "municipality")
    assert m.set_index("area_code").loc["01100", "med"] == 650  # 区を市にまとめる


def test_specialty_denominators():
    _, (ped, _) = _run("pediatricians_per_100k_under15", "koso_kuiki")
    p = ped.set_index("area_code")
    assert p.loc["0104", "pop_0_14"] == 4200 and p.loc["0104", "pediatrics"] == 40
    _, (ob, _) = _run("obgyn_physicians_per_100k_women15_49", "koso_kuiki")
    o = ob.set_index("area_code")
    # 産婦人科系は産婦人科＋産科＋婦人科。分母は15〜49歳の女性（年齢別サンプルの女性の5歳階級7つの和）
    assert o.loc["0104", "obgyn"] == 30 and o.loc["4312", "obgyn"] == 12
    assert o.loc["4310", "obgyn_per_100k"] == 0.0
    age = pd.read_csv("tests/fixtures/population_jumin_age_sample.csv", dtype=str)
    f = age[(age["sex"] == "female") & age["municipality_code"].isin(["01101", "01102"])]
    cols = ["age_15_19", "age_20_24", "age_25_29", "age_30_34", "age_35_39", "age_40_44", "age_45_49"]
    assert o.loc["0104", "pop_women_15_49"] == f[cols].astype(int).sum().sum()
    _, (sur, _) = _run("surgical_physicians_per_100k", "koso_kuiki")
    s = sur.set_index("area_code")
    assert s.loc["0104", "surgical"] == 70 and s.loc["0104", "surgical_share_pct"] == pytest.approx(70 / 650 * 100, abs=0.05)
