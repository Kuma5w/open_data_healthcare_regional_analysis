"""地域プロファイル（profiles/*.yaml → site/profiles/）。値は site/results の結果を写すだけで、新しく作るのは合計と、定義に書いた比だけ。"""

import copy
import json

import pytest

from chiiki_od import catalog, paths, profile, results


@pytest.fixture(scope="module")
def built():
    return profile.build("region_profile")


def _result(ind):
    return json.loads((results.results_dir() / f"{ind}.json").read_text(encoding="utf-8"))


def test_definition_is_consistent():
    spec = profile.load("region_profile")
    assert profile.errors(spec, "profiles/region_profile.yaml") == []
    assert [b["id"] for b in spec["blocks"]] == ["population", "viability", "acute", "access", "chronic"]
    # 「これから作る指標」には、名前と必要なデータが書いてある（埋まったブロックは空でよい）
    assert all(p["name"] and p["needs"] for b in spec["blocks"] for p in b.get("planned", []))
    assert sum(len(b.get("planned", [])) for b in spec["blocks"]) > 0
    assert profile.check().ok


def test_definition_errors_are_reported():
    spec = profile.load("region_profile")
    bad = copy.deepcopy(spec)
    bad["blocks"][1]["items"].append({"key": "hospitals", "label": "病院数", "source": "hospitals_per_100k", "column": "hospitals"})
    bad["blocks"][0]["items"].append({"key": "x", "label": "x", "source": "no_such_indicator", "column": "a"})
    bad["overview"] = ["no_such_key"]
    errs = profile.errors(bad, "p", {"hospitals_per_100k"})
    assert any("key 'hospitals'" in e for e in errs)
    assert any("no_such_indicator" in e for e in errs)
    assert any("overview" in e for e in errs)


def test_national_totals_agree_across_units(built):
    doc, _ = built
    nat = [v["national"] for v in doc["views"].values()]
    # 実数の全国計は、小数の丸めのある可住地面積を除き、どの単位でも同じ
    for key in ("pop_total", "pop_65plus", "pop_75plus", "hospitals", "beds_acute_all", "beds_active", "share_65plus", "growth_inpatient_2040"):
        assert len({n[key] for n in nat}) == 1, key
    assert nat[0]["pop_total"] == 123767642 and nat[0]["hospitals"] == 8001


def test_measures_are_copied_from_results(built):
    doc, tables = built
    src = _result("hospitals_per_100k")["views"]["koso_kuiki"]
    v = doc["views"]["koso_kuiki"]
    i = v["codes"].index("4309")  # 熊本県 芦北
    j = [r[0] for r in src["rows"]].index("4309")
    col = [c["name"] for c in src["columns"]].index("hospitals_per_100k")
    assert v["values"]["hospitals_per_100k"][i] == src["rows"][j][col] == 25.2
    assert v["national"]["hospitals_per_100k"] == src["stats"]["hospitals_per_100k"]["national"]["pooled"]
    assert v["by_pref"]["43"]["hospitals_per_100k"] == src["stats"]["hospitals_per_100k"]["by_pref"]["43"]["pooled"]
    cmp = src["compare"]["hospitals_per_100k"]
    assert v["ratio"]["hospitals_per_100k"][i] == cmp["refs"]["national"]["ratio"][j] == 3.9
    assert v["flags"]["hospitals_per_100k"]["position"][i] == cmp["funnel"]["position"][j]
    assert v["flags"]["hospitals_per_100k"]["wide"][i] is cmp["funnel"]["wide"][j]
    assert v["values"]["area_type"][i] == "人口の少ない地域"
    # CSV の表は、値の列と、全国比のある項目の __ratio の列
    t = tables["koso_kuiki"].set_index("area_code")
    assert t.loc["4309", "hospitals_per_100k__ratio"] == 3.9 and "pop_total__ratio" not in t.columns


def test_measures_carry_their_counts(built):
    """人口あたりの値には、もとの実数（分子・分母）と、全国並みの数・差を添える（指標の結果の値のまま）。"""
    doc, tables = built
    src = _result("hospitals_per_100k")["views"]["koso_kuiki"]
    v = doc["views"]["koso_kuiki"]
    i, j = v["codes"].index("4309"), [r[0] for r in src["rows"]].index("4309")
    p = v["parts"]["hospitals_per_100k"]
    assert (p["numerator"][i], p["denominator"][i]) == (10, 39676)
    refs = src["compare"]["hospitals_per_100k"]["refs"]["national"]
    assert (p["expected"][i], p["diff"][i]) == (refs["expected"][j], refs["diff"][j]) == (2.6, 7.4)
    m = next(x for x in v["items"] if x["key"] == "hospitals_per_100k")
    assert (m["numerator_unit"], m["denominator_unit"], m["parts"]) == ("施設", "人", "both")
    # 可住地面積あたりは分母が面積、介護の事業所は分子だけを画面に出す
    assert v["parts"]["hospitals_per_100km2"]["denominator"][i] == 106.2
    assert next(x for x in v["items"] if x["key"] == "homecare")["parts"] == "numerator"
    # 値は 分子 ÷ 分母 × scale と合う
    assert round(p["numerator"][i] / p["denominator"][i] * 100000, 2) == v["values"]["hospitals_per_100k"][i]
    # 実数の項目・比の項目には付かない。CSV には列として入る
    assert "pop_total" not in v["parts"] and "share_65plus" not in v["parts"]
    t = tables["koso_kuiki"].set_index("area_code")
    assert t.loc["4309", "hospitals_per_100k__numerator"] == 10 and t.loc["4309", "hospitals_per_100k__expected"] == 2.6


def test_ratio_items_are_ratios_of_sums(built):
    doc, _ = built
    v = doc["views"]["prefecture"]
    i = v["codes"].index("43")
    assert v["values"]["share_65plus"][i] == round(v["values"]["pop_65plus"][i] / v["values"]["pop_total"][i] * 100, 1)
    assert v["national"]["share_65plus"] == round(v["national"]["pop_65plus"] / v["national"]["pop_total"] * 100, 1)
    # 都道府県の単位では、都道府県計はその都道府県の値
    assert v["by_pref"]["43"]["hospitals"] == v["values"]["hospitals"][i]
    # 需要の伸びは、指標の結果にある全国の伸び（入院 1.074）と同じ
    assert v["national"]["growth_inpatient_2040"] == 1.074
    # 地域類型は二次医療圏・構想区域だけ
    assert "area_type" not in v["values"] and "area_type" in doc["views"]["secondary_medical_area"]["values"]


def test_membership_links_municipalities_to_areas(built):
    doc, _ = built
    mem = doc["membership"]["koso_kuiki"]
    assert mem["43100"] == ["4312"]  # 熊本市 → 熊本・上益城
    # 区が2つの構想区域に分かれる政令指定都市（川崎市）は、両方の区域に属する
    assert {c: ks for c, ks in mem.items() if len(ks) > 1} == {"14130": ["1405", "1404"]}
    assert set(mem) <= set(doc["views"]["municipality"]["codes"])


def test_export_writes_json_and_csv_and_keeps_unchanged_file(tmp_path):
    out = profile.export("region_profile", out_dir=tmp_path)
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["format"] == profile.FORMAT and doc["units"][0] == "koso_kuiki"
    for unit, v in doc["views"].items():
        assert (tmp_path / f"region_profile.{unit}.csv").exists()
        assert all(len(x) == len(v["codes"]) for x in v["values"].values())
    before = out.read_text(encoding="utf-8")
    profile.export("region_profile", out_dir=tmp_path)  # 中身が同じなら書き直さない（生成日時を変えない）
    assert out.read_text(encoding="utf-8") == before


def test_site_profile_is_up_to_date():
    """公開している site/profiles は、いまの定義と指標の結果から作ったものと同じ。"""
    spec = profile.load("region_profile")
    site = json.loads((profile.profiles_dir() / "region_profile.json").read_text(encoding="utf-8"))
    assert profile.status(spec, site) == []
    doc, _ = profile.build("region_profile")
    assert profile._same(site, json.loads(profile._dump(doc)))
    stale = {**site, "sources": [{**s, "generated_at": "x"} for s in site["sources"]]}
    assert profile.status(spec, stale)


def test_catalog_lists_profiles(tmp_path, monkeypatch):
    real = paths.SITE
    monkeypatch.setattr(paths, "SITE", tmp_path)
    assert catalog.build()["profiles"] == []  # site/profiles がなければ空（サイトのナビに出ない）
    monkeypatch.setattr(profile, "profiles_dir", lambda: real / "profiles")
    monkeypatch.setattr(results, "results_dir", lambda: real / "results")
    p = catalog.build()["profiles"][0]
    assert p["id"] == "region_profile" and p["path"] == "profiles/region_profile.json" and p["stale"] == []


def test_items_can_be_limited_to_units(built):
    """units を書いた項目（急性期拠点機能の目安）は、その単位にだけ出す。"""
    doc, tables = built
    for u, v in doc["views"].items():
        keys = {m["key"] for m in v["items"]}
        assert ("acute_hub_per_300k" in keys) == (u in ("koso_kuiki", "secondary_medical_area")), u
        assert ("acute_hub_per_300k" in tables[u].columns) == (u in ("koso_kuiki", "secondary_medical_area")), u
    # 推計人口の増減（funnel: false）は、全国比を写し、ファネルの位置は写さない
    v = doc["views"]["koso_kuiki"]
    assert "pop_ratio_2040" in v["ratio"] and "pop_ratio_2040" not in v["flags"]
    spec = profile.load("region_profile")
    bad = copy.deepcopy(spec)
    bad["blocks"][1]["items"][-1]["units"] = ["koso_kuiki", "no_such_unit"]
    assert any("units" in e for e in profile.errors(bad, "p"))


def test_items_can_be_left_out_of_print(built):
    """print: false の項目は、画面と CSV には出し、印刷しない印（ブロックの items の print）を付ける。"""
    doc, tables = built
    acute = next(b for b in doc["blocks"] if b["id"] == "acute")
    flags = {it["key"]: it.get("print", True) for it in acute["items"]}
    assert flags["dpc_discharges"] is False and flags["dpc_surgery_share"] is False
    assert flags["ga_surgeries"] is True
    assert "dpc_discharges" in tables["koso_kuiki"].columns
    spec = profile.load("region_profile")
    bad = copy.deepcopy(spec)
    bad["blocks"][2]["items"][0]["print"] = True
    assert any("print" in e for e in profile.errors(bad, "p"))
