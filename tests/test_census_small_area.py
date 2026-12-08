"""国勢調査 小地域集計のパーサーと、一人暮らしの高齢者の割合（elderly_living_alone_share）を合成サンプルで確かめる。"""

import pandas as pd
import pytest

from chiiki_od import census_small_area as csa
from chiiki_od import paths, runner

H03 = paths.FIXTURES / "census_small_area_h03_sample.csv"
H06 = paths.FIXTURES / "census_small_area_h06_01_sample.csv"


def test_number_symbols():
    assert csa._number("-") == 0
    assert csa._number("X") is None
    assert csa._number("1,234") == 1234


def test_parse_households():
    df, rep = csa.parse_table(H06, "households")
    assert rep["subtotal_mismatches"] == []
    assert set(df["category"]) == {"all", "with_under6", "with_under18", "with_65plus", "only_65plus"}
    assert rep["levels"] == {"市区町村": 3, "町丁字（下の階層なし）": 7, "大字（丁目の合計）": 1, "丁目": 2}
    # 秘匿の地域は欠損になり、秘匿先と合算地域の情報が残る
    sec = df[(df.category == "all") & (df.secret == "秘匿地域")].iloc[0]
    assert sec["key_code"] == "431010020" and sec["secret_to"] == "0030"
    assert pd.isna(sec["elderly_single"]) and pd.isna(sec["households"])
    to = df[(df.category == "all") & (df.key_code == "431010030")].iloc[0]
    assert to["merged_from"] == "0020"
    # 「-」は0（6歳未満のいる世帯に単独世帯はない）
    assert (df.loc[df.category == "with_under6", "single"] == 0).all()
    # 市区町村の行は町丁字コードが空
    assert df.loc[df.level == 1, "small_area_code"].eq("").all()


def test_parse_age():
    df, rep = csa.parse_table(H03, "age")
    assert rep["subtotal_mismatches"] == []
    assert set(df["category"]) == {"total", "male", "female"}
    m = csa.municipal(df, "total", ["age_65plus", "age_unknown", "mean_age"]).set_index("municipality_code")
    assert m.loc["43213", "age_65plus"] == 544
    assert m["mean_age"].dtype == "Float64"
    # 男＋女＝総数
    t = csa.municipal(df, "total", ["total"]).set_index("municipality_code")["total"]
    s = csa.municipal(df, "male", ["total"]).set_index("municipality_code")["total"] + csa.municipal(
        df, "female", ["total"]
    ).set_index("municipality_code")["total"]
    assert t.equals(s)


def test_parse_rejects_wrong_table():
    with pytest.raises(ValueError, match="第6-1表"):
        csa.parse_table(H03, "households")


def test_subtotal_mismatch_is_reported(tmp_path):
    lines = H06.read_bytes().decode("cp932").split("\r\n")
    i = next(i for i, line in enumerate(lines) if ",総数,43101,0010," in line)
    cells = lines[i].split(",")
    cells[13] = str(int(cells[13]) + 100)  # 安心町の一般世帯の総数を書き換える
    lines[i] = ",".join(cells)
    p = tmp_path / "h06.csv"
    p.write_bytes("\r\n".join(lines).encode("cp932"))
    _, rep = csa.parse_table(p, "households")
    assert len(rep["subtotal_mismatches"]) == 1 and rep["subtotal_mismatches"][0].startswith("all 43101:")


@pytest.fixture(scope="module")
def mod():
    return runner.load_module("elderly_living_alone_share")


def _d(res):
    return res.set_index("area_code")


def test_municipality(mod):
    res, notes = mod.compute(**mod.load_inputs(sample=True))
    d = _d(res)
    assert list(d.index) == ["43100", "43213"]
    # 熊本市は区（中央区・東区）を足し上げる。中央区＝レベル2・3の合計（秘匿の見本町は合算先の仮町に含まれる）
    assert d.loc["43100", "elderly_single"] == (60 + 114 + 141) + (120 + 54)
    assert d.loc["43213"].tolist()[1:4] == [114, 544, 21.0]
    assert d.loc["43100", "living_alone_pct"] == round(489 / 2394 * 100, 1)
    assert "age_unknown_pct" in d.columns
    joined = " ".join(notes)
    assert "区の人口を足し上げた" in joined and "原数値" in joined


def test_ward_level_and_units(mod):
    inputs = mod.load_inputs(sample=True)
    w, _ = mod.compute(**inputs, ward_level=True)
    assert set(w["area_code"]) == {"43101", "43102", "43213"}
    p, _ = mod.compute(**inputs, unit="prefecture")
    assert p["area_code"].tolist() == ["43"]
    assert p["elderly_single"].iat[0] == w["elderly_single"].sum()
    assert p["pop_65plus"].iat[0] == w["pop_65plus"].sum()
    k, _ = mod.compute(**inputs, unit="koso_kuiki")
    assert set(k["area_code"]) == {"4302", "4312"}
    # 省略（None）は市区町村
    n, _ = mod.compute(**inputs, unit=None)
    assert n["area_code"].tolist() == ["43100", "43213"]


def test_small_area(mod):
    res, notes = mod.compute(**mod.load_inputs(sample=True), small_area=True)
    assert len(res) == 10 and res["key_code"].is_unique
    sec = res.set_index("key_code").loc["431010020"]
    assert pd.isna(sec["living_alone_pct"]) and sec["secret"] == "秘匿地域"
    # 丁目（レベル4）は大字（レベル3）の内訳
    r = res.set_index("key_code")
    assert r.loc["431010040", "elderly_single"] == r.loc["43101004001", "elderly_single"] + r.loc["43101004002", "elderly_single"]
    # レベル2・3の合計は市区町村の値と一致する
    muni, _ = mod.compute(**mod.load_inputs(sample=True), ward_level=True)
    top = muni.set_index("area_code")["elderly_single"]
    lv = res[res.level.isin([2, 3])].groupby("municipality_code")["elderly_single"].sum()
    assert lv.to_dict() == top.to_dict()
    assert "秘匿の地域 1 行" in " ".join(notes)


def test_runner_small_area_file(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "OUTPUTS", tmp_path)
    res, _, out = runner.run("elderly_living_alone_share", sample=True, small_area=True)
    assert out.name == "elderly_living_alone_share_sample_small_area.csv"
    back = pd.read_csv(out, dtype={"key_code": str, "small_area_code": str})
    assert len(back) == len(res)


def test_cli_rejects_small_area_with_unit(capsys):
    from chiiki_od import cli

    assert cli.main(["run", "elderly_living_alone_share", "--sample", "--small-area", "--unit", "prefecture"]) == 1
    assert "--small-area" in capsys.readouterr().err
