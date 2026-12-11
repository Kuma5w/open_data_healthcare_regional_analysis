"""在宅療養支援診療所・病院の数（厚生局の名簿）と、住所から市区町村を読む処理を、合成サンプルで確かめる。"""

import pandas as pd
import pytest

from chiiki_od import kouseikyoku, runner


def _names():
    pop = pd.DataFrame({
        "municipality_code": ["01101", "01303", "13381", "29211", "04203", "40344", "08222", "20201", "01695"],
        "municipality_name": ["札幌市中央区", "石狩郡当別町", "三宅村", "大和郡山市", "塩竈市", "糟屋郡須惠町", "鹿嶋市", "長野市",
                              "色丹郡色丹村"],
        "level": ["ward", "municipality", "municipality", "municipality", "municipality", "municipality", "municipality",
                  "municipality", "municipality"],
        "pop_total": [1000, 1000, 1000, 1000, 1000, 1000, 1000, 1000, 0],
    })
    return kouseikyoku.municipality_names(pop)


@pytest.mark.parametrize(("pref", "address", "code", "how"), [
    ("01", "札幌市中央区北１条西１－１", "01101", "prefix"),
    ("01", "北海道札幌市中央区北１条", "01101", "prefix"),       # 都道府県名から書いた住所
    ("01", "石狩郡当別町白樺町１", "01303", "prefix"),
    ("01", "当別町白樺町１", "01303", "prefix"),                 # 郡のない住所
    ("29", "大和郡山市北郡山町１", "29211", "prefix"),           # 「郡」を含む市の名前
    ("04", "塩釜市錦町６－３２", "04203", "prefix"),             # 塩竈・塩釜
    ("40", "福岡県糟屋郡須恵町大字旅石１", "40344", "prefix"),   # 須惠・須恵
    ("08", "鹿島市厨２－９", "08222", "prefix"),                 # 鹿嶋・鹿島
    ("13", "三宅島三宅村神着９３７番地", "13381", "inside"),     # 島の名前のあとに村の名前
    ("20", "レインボーテラス内　長野市大字吉１", "20201", "inside"),
    ("01", "色丹村１", None, "none"),                            # 人口0の村は引かない
])
def test_municipality_from_address(pref, address, code, how):
    assert kouseikyoku.municipality_from_address(pref, address, _names()) == (code, how)


def test_homecare_support_counts():
    mod = runner.load_module("homecare_support_per_100k_75plus")
    inputs = mod.load_inputs(sample=True)
    k, notes = mod.compute(**inputs, unit="koso_kuiki")
    d = k.set_index("area_code")
    # 札幌：支援診１（機能強化型）・支援診３・支援病２（機能強化型）。同じ診療所のほかの届出（ニコ）は数えない
    assert d.loc["0104", ["support_facilities", "support_clinics", "support_clinics_enhanced", "support_hospitals",
                          "support_hospitals_enhanced", "backup_hospitals"]].tolist() == [3, 2, 1, 1, 1, 0]
    assert d.loc["0104", "support_per_100k_75plus"] == pytest.approx(75.0)
    # 熊本・上益城：支援診２ア・支援診３、在後病は分子に入れず列に出す
    assert d.loc["4312", ["support_facilities", "backup_hospitals"]].tolist() == [2, 1]
    assert d.loc["4312", "support_per_100k_75plus"] == pytest.approx(125.0)
    assert d.loc["4308", ["support_clinics_enhanced", "support_hospitals"]].tolist() == [1, 1]  # 支援診２イ・支援病３
    assert d.loc["4310", "support_facilities"] == 0  # 人吉市はニコだけ
    assert any("住所から市区町村が読めない医療機関 1" in n for n in notes)
    muni, _ = mod.compute(**inputs, unit="municipality")
    assert muni.set_index("area_code").loc["01100", ["support_facilities", "pop_75plus"]].tolist() == [3, 6000]
