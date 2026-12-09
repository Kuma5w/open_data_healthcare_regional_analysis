"""一般世帯に占める高齢者の世帯の割合（高齢夫婦のみ・高齢者だけ・65歳以上の単独）を、国勢調査の合成サンプルで確かめる。"""

import pytest

from chiiki_od import runner

# 合成サンプル（tests/fixtures/census_small_area_h06_01_sample.csv）の市区町村の行
#   一般世帯：中央区 580・東区 326・宇城市 207
#   高齢夫婦のみ：28・16・10、65歳以上の単独：315・174・114、65歳以上の世帯員のみ：339・187・122
#   家族類型「不詳」：1・1・0
CASES = [
    ("elderly_couple_household_share", "hh_elderly_couple", "elderly_couple_hh_pct", (28, 16, 10)),
    ("elderly_only_household_share", "hh_only_65plus", "only65_hh_pct", (339, 187, 122)),
    ("elderly_single_household_share", "elderly_single", "elderly_single_hh_pct", (315, 174, 114)),
]


@pytest.mark.parametrize(("ind", "num", "value", "nums"), CASES)
def test_municipality_and_wards(ind, num, value, nums):
    mod = runner.load_module(ind)
    inputs = mod.load_inputs(sample=True)
    res, notes = mod.compute(**inputs)
    d = res.set_index("area_code")
    assert list(d.index) == ["43100", "43213"]
    # 熊本市は区を足し上げる
    assert d.loc["43100", num] == nums[0] + nums[1]
    assert d.loc["43100", "households"] == 580 + 326
    assert d.loc["43100", value] == round((nums[0] + nums[1]) / 906 * 100, 1)
    assert d.loc["43213", value] == round(nums[2] / 207 * 100, 1)
    assert d.loc["43100", "family_type_unknown_pct"] == round(2 / 906 * 100, 1)
    assert d.loc["43213", "family_type_unknown_pct"] == 0
    assert "age_unknown_pct" in d.columns
    assert "一般世帯" in " ".join(notes)
    w, _ = mod.compute(**inputs, ward_level=True)
    assert w.set_index("area_code")[num].to_dict() == dict(zip(["43101", "43102", "43213"], nums, strict=True))


@pytest.mark.parametrize(("ind", "num", "value", "nums"), CASES)
def test_units(ind, num, value, nums):
    mod = runner.load_module(ind)
    inputs = mod.load_inputs(sample=True)
    p, _ = mod.compute(**inputs, unit="prefecture")
    assert p["area_code"].tolist() == ["43"]
    assert p[num].iat[0] == sum(nums) and p["households"].iat[0] == 580 + 326 + 207
    k, _ = mod.compute(**inputs, unit="koso_kuiki")
    assert k.set_index("area_code")[num].to_dict() == {"4302": nums[2], "4312": nums[0] + nums[1]}


def test_single_shares_numerator_with_per_person_indicator():
    # 世帯あたりと人あたり（elderly_living_alone_share）は、分子（65歳以上の単独世帯数）が同じ
    hh = runner.load_module("elderly_single_household_share")
    pp = runner.load_module("elderly_living_alone_share")
    a, _ = hh.compute(**hh.load_inputs(sample=True))
    b, _ = pp.compute(**pp.load_inputs(sample=True))
    assert a.set_index("area_code")["elderly_single"].equals(b.set_index("area_code")["elderly_single"])


def test_category_mismatch_is_rejected():
    from chiiki_od import census_small_area as csa

    mod = runner.load_module("elderly_only_household_share")
    inputs = mod.load_inputs(sample=True)
    h = inputs["households"]
    drop = (h["category"] == "only_65plus") & (h["municipality_code"] == "43213")
    with pytest.raises(ValueError, match="一致しません"):
        csa.household_share(h[~drop], inputs["age"], "only_65plus", "households", "n", "v")
