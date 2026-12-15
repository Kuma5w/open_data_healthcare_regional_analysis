"""比べる相手との差・比と、ファネルプロットの範囲（chiiki_od.compare）。"""

import json
import shutil

import numpy as np
import pandas as pd
import pytest

from chiiki_od import compare, paths, results, specs

RATE = {"column": "rate", "kind": "rate", "numerator": "n", "denominator": "d", "scale": 1000, "digits": 2, "label": "人口あたり"}
COUNT = {"column": "n", "kind": "count", "digits": 0, "label": "実数"}


def _df():
    # 2つの都道府県（01・02）に3地域ずつ。値の列は分子 ÷ 分母 × 1000
    df = pd.DataFrame({
        "area_code": ["0101", "0102", "0103", "0201", "0202", "0203"],
        "area_name": list("abcdef"),
        "n": [10, 20, 30, 5, 5, 30],
        "d": [1000, 1000, 2000, 1000, 500, 1500],
    })
    df["rate"] = df["n"] / df["d"] * 1000
    return df


def test_expected_difference_and_ratio_for_each_reference():
    df = _df()
    types = {"0101": "metro", "0102": "sparse", "0103": "metro", "0201": "sparse", "0202": "sparse", "0203": "metro"}
    out = compare.compare(df, RATE, "area_code", "koso_kuiki", types, 2)
    # 全国の計：100 ÷ 7000。期待数 = 計 × 分母、差 = 分子 − 期待数、比 = 分子 ÷ 期待数
    p = 100 / 7000
    assert out["national"]["expected"][0] == round(p * 1000, 1)
    assert out["national"]["diff"][0] == round(10 - p * 1000, 1)
    assert out["national"]["ratio"][0] == round(10 / (p * 1000), 2)
    # 同じ都道府県（01：60 ÷ 4000）
    assert out["pref"]["expected"][2] == round(60 / 4000 * 2000, 1)
    # 同じ地域類型（metro：70 ÷ 4500）
    assert out["type"]["expected"][5] == round(70 / 4500 * 1500, 1)
    # 期待数の合計は分子の合計に一致する（比べる相手の計で割り戻しているため）
    assert sum(out["national"]["expected"]) == pytest.approx(100, abs=0.5)
    # 都道府県の単位では、同じ都道府県と比べない。実数は比べない
    assert "pref" not in compare.compare(df, RATE, "area_code", "prefecture", None, 2)
    assert compare.compare(df, COUNT, "area_code", "koso_kuiki", None, 0) is None


def test_missing_values_are_left_out_of_the_reference():
    df = _df()
    df.loc[0, "rate"] = np.nan  # 値のない地域は計に入れず、その地域の期待数も出さない
    out = compare.compare(df, RATE, "area_code", "koso_kuiki", None, 2)
    assert out["national"]["expected"][0] is None and out["national"]["ratio"][0] is None
    assert out["national"]["expected"][1] == round(90 / 6000 * 1000, 1)


def test_overdispersion_is_trimmed_mean_of_squares_and_at_least_one():
    assert compare.overdispersion(np.array([0.5, -0.5, 0.1])) == 1.0  # 10地域未満は1
    z = np.array([0.1] * 9 + [-0.1] * 9 + [50.0, -50.0])
    assert compare.overdispersion(z) == 1.0  # 外れ値は打ち切る。1より小さければ1
    z = np.array([3.0, -3.0] * 10)
    assert compare.overdispersion(z) == pytest.approx(9.0)


def test_funnel_limits_positions_and_small_counts():
    rng = np.random.default_rng(1)
    d = np.r_[np.full(40, 10_000), [50, 100, 10_000, 10_000]]
    n = np.r_[rng.binomial(10_000, 0.01, 40), [0, 1, 300, 20]]
    df = pd.DataFrame({"area_code": [f"{i:04d}" for i in range(len(d))], "n": n, "d": d})
    df["rate"] = df["n"] / df["d"] * 1000
    f = compare.funnel(df, RATE, 2)
    p = n.sum() / d.sum()
    assert f["center"] == pytest.approx(p * 1000, abs=1e-3)
    assert f["model"] == "binomial" and f["denominator"] == "d" and f["phi"] >= 1
    # 範囲は分母が大きいほど狭い。99.8％の範囲は95％の範囲を含む
    c = f["curve"]
    assert c["den"][0] == 50 and c["den"][-1] == 10_000
    width = np.array(c["hi95"]) - np.array(c["lo95"])
    assert all(np.diff(width) <= 1e-9)
    assert all(h998 >= h95 for h998, h95 in zip(c["hi998"], c["hi95"], strict=True))
    assert min(c["lo998"]) >= 0
    # 3% の地域は99.8％の範囲より上、0.2% の地域は下
    assert f["position"][42] == 2 and f["position"][43] in (-1, -2)
    # 少数：全国並みの期待数が 3.84 未満（分母50・100）
    assert f["wide"][40] and f["wide"][41] and not f["wide"][0]
    assert compare.funnel(df, COUNT, 0) is None


def test_poisson_model_when_counts_can_exceed_the_denominator():
    # 可住地面積あたりのように、分子が分母を超えうるものはポアソン
    df = pd.DataFrame({"area_code": ["01", "02", "03", "04"], "n": [120, 30, 5, 40], "d": [10.0, 50.0, 3.0, 25.0]})
    df["rate"] = df["n"] / df["d"] * 100
    f = compare.funnel(df, RATE | {"scale": 100}, 2)
    assert f["model"] == "poisson"


def test_results_carry_compare_and_long_table(tmp_path):
    p = results.export("hospitals_per_100k", sample=True, out_dir=tmp_path)
    doc = json.loads(p.read_text(encoding="utf-8"))
    v = doc["views"]["koso_kuiki"]
    cmp = v["compare"]
    kinds = {m["column"]: m["kind"] for m in v["measures"]}
    # 比の値の種類にだけ付く。実数には付かない
    assert set(cmp) == {c for c, k in kinds.items() if k != "count"}
    part = cmp["hospitals_per_100k"]
    assert set(part["refs"]) == {"national", "pref", "type"}
    assert len(part["refs"]["national"]["expected"]) == len(v["rows"]) == len(part["funnel"]["position"])
    assert "pref" not in doc["views"]["prefecture"]["compare"]["hospitals_per_100k"]["refs"]
    # 縦長の表（chiiki-od compare の CSV）
    t = compare.long_table(v)
    assert list(t.columns) == ["area_code", "area_name", "measure", "measure_label", "value", "reference", "reference_label",
                               "reference_group", "expected", "difference", "ratio", "funnel_position", "wide_interval"]
    assert set(t["reference"]) == {"national", "pref", "type"}
    assert t.loc[t["reference"] != "national", "funnel_position"].isna().all()
    assert set(t.loc[t["reference"] == "type", "reference_group"]) <= set(v["groups"]["area_type"]["labels"].values())


def test_rederive_keeps_rows_and_rebuilds_compare(tmp_path):
    src = paths.ROOT / "site" / "results" / "psychiatrists_per_100k_pref.json"
    shutil.copy(src, tmp_path / src.name)
    old = json.loads(src.read_text(encoding="utf-8"))
    stripped = json.loads(src.read_text(encoding="utf-8"))
    for v in stripped["views"].values():
        v.pop("compare", None)
    (tmp_path / src.name).write_text(json.dumps(stripped, ensure_ascii=False), encoding="utf-8")
    new = json.loads(results.rederive("psychiatrists_per_100k_pref", out_dir=tmp_path).read_text(encoding="utf-8"))
    assert new["generated_at"] == old["generated_at"] and new["inputs"] == old["inputs"]
    for unit, v in new["views"].items():
        assert v["rows"] == old["views"][unit]["rows"]
        assert v["compare"] == old["views"][unit]["compare"]


def test_cli_writes_the_long_table(tmp_path, capsys):
    from chiiki_od import cli

    out = tmp_path / "h.csv"
    assert cli.main(["compare", "hospitals_per_100k", "--unit", "koso_kuiki", "--out", str(out)]) == 0
    assert out.read_bytes().startswith(b"\xef\xbb\xbf")
    t = pd.read_csv(out, dtype={"area_code": str})
    assert {"national", "pref", "type"} == set(t["reference"]) and t["area_code"].str.len().eq(4).all()
    # 医療機関の単位には比べる相手がない
    assert cli.main(["compare", "recovery_bed_share", "--unit", "facility", "--out", str(tmp_path / "f.csv")]) != 0
    assert "差・比がありません" in capsys.readouterr().err


def test_wide_table_puts_measures_side_by_side(tmp_path, capsys):
    from chiiki_od import cli

    p = results.export("hospitals_per_100k", sample=True, out_dir=tmp_path)
    v = json.loads(p.read_text(encoding="utf-8"))["views"]["koso_kuiki"]
    t = compare.wide_table(v)
    cols = [m["column"] for m in v["measures"]]
    # 地域ごとに1行。値の種類ごとに値と、比の値の種類なら全国との比
    assert len(t) == len(v["rows"]) and list(t.columns[:2]) == ["area_code", "area_name"]
    assert all(c in t.columns for c in cols)
    kinds = {m["column"]: m["kind"] for m in v["measures"]}
    assert {c[: -len("__ratio")] for c in t.columns if c.endswith("__ratio")} == {c for c, k in kinds.items() if k != "count"}
    i = 0
    assert t.loc[i, "hospitals_per_100k__ratio"] == v["compare"]["hospitals_per_100k"]["refs"]["national"]["ratio"][i]
    # 全国との比が1以上 ⇔ 値が全国の計以上（散布図の4つの区分。比は小数2桁に丸めてあるので、境目の近くは除いて確かめる）
    pooled = v["stats"]["hospitals_per_100k"]["national"]["pooled"]
    far = (t["hospitals_per_100k"] - pooled).abs() > pooled * 0.01
    assert ((t["hospitals_per_100k__ratio"] >= 1) == (t["hospitals_per_100k"] >= pooled))[far].all()
    # 同じ類型との比
    tt = compare.wide_table(v, "type")
    assert tt.loc[i, "hospitals_per_100k__ratio"] == v["compare"]["hospitals_per_100k"]["refs"]["type"]["ratio"][i]
    # CLI
    out = tmp_path / "w.csv"
    assert cli.main(["compare", "hospitals_per_100k", "--unit", "koso_kuiki", "--wide", "--out", str(out)]) == 0
    w = pd.read_csv(out, dtype={"area_code": str})
    assert "hospitals_per_100km2__ratio" in w.columns and w["area_code"].str.len().eq(4).all()
    assert cli.main(["compare", "hospitals_per_100k", "--unit", "prefecture", "--wide", "--reference", "pref", "--out", str(out)]) != 0
    assert "比べる相手 pref がありません" in capsys.readouterr().err


def test_funnel_is_hidden_when_overdispersion_is_extreme():
    """地域の違いが偶然の増減を大きく超える（φ が100を超える）ときは、範囲の線と位置を出さない。少数の印は残す。"""
    rng = np.random.default_rng(3)
    d = np.r_[rng.integers(20_000, 200_000, 60), [100]]
    share = np.r_[rng.uniform(0.05, 0.95, 60), [0.0]]  # 人口の割合のように、地域で大きく違う値
    df = pd.DataFrame({"area_code": [f"{i:04d}" for i in range(len(d))], "n": np.round(d * share).astype(int), "d": d})
    df["rate"] = df["n"] / df["d"] * 1000
    f = compare.funnel(df, RATE, 2)
    assert f["phi"] > compare.PHI_MAX and f["hidden"] == "overdispersion" and f["phi_max"] == 100
    assert "curve" not in f and f["position"] == [None] * len(df)
    assert f["center"] == pytest.approx(df["n"].sum() / df["d"].sum() * 1000, abs=1e-3)
    assert len(f["wide"]) == len(df) and not f["wide"][0]
    assert compare.hide_if_overdispersed(f) is f  # すでに外してあれば、そのまま
    t = compare.long_table({"columns": [{"name": c} for c in df.columns], "rows": df.to_numpy().tolist(),
                            "measures": [{"column": "rate", "label": "率"}],
                            "compare": {"rate": {"refs": compare.compare(df, RATE, "area_code", "prefecture", None, 2), "funnel": f}}})
    assert t["funnel_position"].isna().all()


def test_hide_rule_uses_the_rounded_phi_in_the_file():
    full = {"center": 1.0, "phi": 100.0, "model": "poisson", "denominator": "d", "curve": {"den": [1]}, "position": [1, 0], "wide": [False, True]}
    assert compare.hide_if_overdispersed(full) is full  # ちょうど100は出す（100を超えるときに出さない）
    hidden = compare.hide_if_overdispersed({**full, "phi": 100.01})
    assert hidden["hidden"] == "overdispersion" and hidden["position"] == [None, None] and hidden["wide"] == [False, True]
    assert "curve" not in hidden and hidden["phi"] == 100.01


def test_rederive_accepts_a_card_that_only_adds_measures(tmp_path, monkeypatch):
    """カードの値の種類（output.measures）と版だけを変えたときは、行から作り直せる。同じ種類の値を2つ置ける。"""
    cid = "psychiatrists_per_100k_pref"
    src = paths.ROOT / "site" / "results" / f"{cid}.json"
    shutil.copy(src, tmp_path / src.name)
    old = json.loads(src.read_text(encoding="utf-8"))
    card = specs.load_card(cid)
    base = card["output"].get("measures") or results._default_measures(card["output"])
    extra = {"column": "designated_physicians_ft_per_100k", "kind": "rate", "label": "精神保健指定医",
             "numerator": "designated_physicians_ft", "denominator": "population", "scale": 100000}
    changed = {**card, "version": "9.9.9", "output": {**card["output"], "measures": [*base, extra]}}
    monkeypatch.setattr(specs, "load_card", lambda i: changed if i == cid else card)
    new = json.loads(results.rederive(cid, out_dir=tmp_path).read_text(encoding="utf-8"))
    assert new["card_version"] == "9.9.9" and new["generated_at"] == old["generated_at"] and new["inputs"] == old["inputs"]
    v, ov = new["views"]["prefecture"], old["views"]["prefecture"]
    assert v["rows"] == ov["rows"]
    kinds = [m["kind"] for m in v["measures"]]
    assert kinds.count("rate") == 2 and v["measures"][-1]["column"] == "designated_physicians_ft_per_100k"
    # 足した値の全国計は、行の分子・分母の合計から
    cols = [c["name"] for c in v["columns"]]
    n = sum(r[cols.index("designated_physicians_ft")] for r in v["rows"])
    d = sum(r[cols.index("population")] for r in v["rows"])
    assert v["stats"]["designated_physicians_ft_per_100k"]["national"]["pooled"] == pytest.approx(n / d * 100000, abs=0.01)
    # もとからある値の要約は変わらない
    first = v["measures"][0]["column"]
    assert v["stats"][first] == ov["stats"][first]


def test_rederive_refuses_when_the_script_changed(tmp_path, monkeypatch):
    cid = "psychiatrists_per_100k_pref"
    src = paths.ROOT / "site" / "results" / f"{cid}.json"
    shutil.copy(src, tmp_path / src.name)
    monkeypatch.setattr(results, "script_hash", lambda card: "0" * 64)
    with pytest.raises(ValueError, match="行から作り直せません"):
        results.rederive(cid, out_dir=tmp_path)
