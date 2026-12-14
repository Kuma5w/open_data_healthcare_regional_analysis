"""医師・歯科医師・薬剤師統計の歯科医師（第22表）・薬剤師（第14表）と、6つの指標を合成サンプルで確かめる。"""

from __future__ import annotations

import pandas as pd
import pytest

from chiiki_od import doctor, runner

UNITS = ["koso_kuiki", "secondary_medical_area", "municipality", "prefecture"]


def _write_table(path, title: str, mapping: dict[str, str], note: str | None = None, rows: list[str] = ()):
    """本物と同じ形（見出しを何段かに分けた CSV、cp932）の小さな表を書く。"""
    heads = [k.split("/") for k in mapping]
    depth = max(len(h) for h in heads)
    lines = ["令和６年,医師・歯科医師・薬剤師統計,令和６（2024）年12月31日現在,人", f"　,{title}"]
    if note:
        lines.append(note)
    for d in range(depth):
        lines.append("," + ",".join(h[d] if d < len(h) else "" for h in heads))
    lines += list(rows)
    path.write_bytes("\n".join(lines).encode("cp932"))


def test_parse_dentist_table(tmp_path):
    n = len(doctor.DENTIST_WORK)
    p = tmp_path / "sika22.csv"
    _write_table(p, "歯科医師　第２２表　歯科医師数，主たる従業地による二次医療圏、市区町村、主たる業務の種別", doctor.DENTIST_WORK, rows=[
        "01北海道," + ",".join(["7"] + ["-"] * (n - 1)),
        "0104札幌," + ",".join(["7"] + ["-"] * (n - 1)),
        "01101中央区," + ",".join(["7"] + ["-"] * (n - 1)),
    ])
    df = doctor.parse_work_table(p, doctor.DENTIST_WORK, "歯科医師 第22表")
    assert list(df.columns[5:]) == list(doctor.DENTIST_WORK.values())
    assert df["level"].tolist() == ["prefecture", "secondary", "ward"]
    assert df.loc[2, "dentists"] == 7 and df.loc[2, "public_health"] == 0
    assert "occupational" not in df.columns  # 歯科医師の表には産業医の内訳がない


def test_parse_pharmacist_table_with_note(tmp_path):
    n = len(doctor.PHARMACIST_WORK)
    p = tmp_path / "yaku14.csv"
    _write_table(p, "薬剤師　第１４表　薬剤師数，主たる従業地による二次医療圏、市区町村、主たる業務の種別", doctor.PHARMACIST_WORK,
                 note="注：「無職の者」の従業地は、住所地で計上している。", rows=[
                     "43熊本県," + ",".join(["3", "2"] + ["-"] * (n - 2)),
                     "4308八代," + ",".join(["3", "2"] + ["-"] * (n - 2)),
                     "43202八代市," + ",".join(["3", "2"] + ["-"] * (n - 2)),
                 ])
    df = doctor.parse_work_table(p, doctor.PHARMACIST_WORK, "薬剤師 第14表")
    assert df.loc[2, "pharmacists"] == 3 and df.loc[2, "pharmacy"] == 2 and df.loc[2, "level"] == "municipality"
    # 内訳の和が合わない行を数える（薬局 2 に対して内訳 0、総数 3 に対して内訳の和 2）
    bad = doctor.check_parts(df, "pharmacist")
    assert bad["pharmacy"] == 3 and bad["pharmacists"] == 3 and bad["med"] == 0


def test_parse_rejects_unknown_heading(tmp_path):
    p = tmp_path / "x.csv"
    _write_table(p, "薬剤師　第１４表", {"総数": "pharmacists", "新しい業務/総数": "x"}, rows=["01北海道,1,1"])
    with pytest.raises(ValueError, match="新しい業務"):
        doctor.parse_work_table(p, doctor.PHARMACIST_WORK, "薬剤師 第14表")


@pytest.mark.parametrize("kind", ["dentist", "pharmacist"])
def test_samples_are_consistent(kind):
    df = doctor.load(sample=True, kind=kind)
    nums = [c for c in df.columns if c not in ("area_code", "area_name", "level", "pref_code", "secondary_area_code")]
    assert doctor.check_sums(df, nums) == {"prefecture": 0, "secondary": 0}
    assert set(doctor.check_parts(df, kind).values()) == {0}


def _units_total(kind: str, cols: list[str]) -> int:
    d = doctor.load(sample=True, kind=kind)
    return int(d[d["level"].isin(doctor.UNITS)][cols].sum().sum())


@pytest.mark.parametrize("cid,kind,num,src", [
    ("dentists_per_100k", "dentist", "med", ["med"]),
    ("hospital_dentists_per_100k", "dentist", "hosp", ["hosp"]),
    ("clinic_dentists_per_100k", "dentist", "clinic", ["clinic"]),
    ("pharmacists_per_100k", "pharmacist", "pharmacy_med", ["pharmacy", "med"]),
    ("pharmacy_pharmacists_per_100k", "pharmacist", "pharmacy", ["pharmacy"]),
    ("hospital_pharmacists_per_100k", "pharmacist", "hosp", ["hosp"]),
])
@pytest.mark.parametrize("unit", UNITS)
def test_indicators_keep_total(cid, kind, num, src, unit):
    mod = runner.load_module(cid)
    res, notes = mod.compute(**mod.load_inputs(sample=True), unit=unit)
    assert int(res[num].sum()) == _units_total(kind, src)
    assert any(f"（{doctor.LABELS[kind]}）" in n for n in notes)


def _koso(cid):
    mod = runner.load_module(cid)
    res, _ = mod.compute(**mod.load_inputs(sample=True), unit="koso_kuiki")
    return res.set_index("area_code")


def test_dentist_values():
    r = _koso("dentists_per_100k")
    # 札幌の区（中央区：病院15・診療所100、北区：病院1・診療所40）を区の人口 35,000 で割る
    assert r.loc["0104", "med"] == 156 and r.loc["0104", "hosp"] == 16 and r.loc["0104", "clinic"] == 140
    assert r.loc["0104", "dentists_per_100k"] == pytest.approx(156 / 35000 * 1e5, abs=0.05)
    assert r.loc["0104", "hosp_per_100k"] == pytest.approx(16 / 35000 * 1e5, abs=0.05)
    h = _koso("hospital_dentists_per_100k")
    assert h.loc["0104", "hosp_univ"] == 12 and h.loc["0104", "hosp_share_pct"] == pytest.approx(16 / 156 * 100, abs=0.05)
    c = _koso("clinic_dentists_per_100k")
    assert c.loc["0104", "clinic_owner"] == 90 and c.loc["0104", "clinic_employed"] == 50


def test_pharmacist_values():
    r = _koso("pharmacists_per_100k")
    # 薬局・医療施設 = 薬局（86＋30）＋ 医療施設（36＋6）。総数は企業・大学・無職なども含む
    assert r.loc["0104", "pharmacy_med"] == 158 and r.loc["0104", "pharmacy"] == 116 and r.loc["0104", "med"] == 42
    assert r.loc["0104", "pharmacists"] > r.loc["0104", "pharmacy_med"]
    assert r.loc["0104", "pharmacists_per_100k"] == pytest.approx(158 / 35000 * 1e5, abs=0.05)
    h = _koso("hospital_pharmacists_per_100k")
    assert h.loc["0104", "hosp"] == 38 and h.loc["0104", "hosp_dispensing"] == 36
    assert h.loc["0104", "hosp_share_pct"] == pytest.approx(38 / 158 * 100, abs=0.05)
    p = _koso("pharmacy_pharmacists_per_100k")
    assert p.loc["0104", "pharmacy_manager"] == 35


def test_doctor_load_unchanged():
    d = doctor.load(sample=True)
    assert "dept_internal" in d.columns and doctor.load(sample=True, kind="doctor").shape == d.shape
    assert isinstance(d, pd.DataFrame)
