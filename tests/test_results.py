"""サイトの「結果を見る」が読むファイル（site/results/）の書き出しと検証。"""

import json

import pytest

from chiiki_od import paths, results, specs


def _export(tmp_path, card_id):
    p = results.export(card_id, sample=True, out_dir=tmp_path)
    return json.loads(p.read_text(encoding="utf-8"))


def test_export_matches_card_output(tmp_path):
    doc = _export(tmp_path, "recovery_bed_share")
    card = specs.load_card("recovery_bed_share")
    assert doc["format"] == 2 and doc["units"] == card["output"]["units"]
    assert doc["sample"] is True and doc["card_version"] == card["version"]
    for unit in card["output"]["units"]:
        v = doc["views"][unit]
        assert [c["name"] for c in v["columns"]] == [c["name"] for c in results.view_columns(card, unit)]
        assert {c["name"]: c["type"] for c in v["columns"]}["area_code"] == "string"
        assert all(len(r) == len(v["columns"]) for r in v["rows"])
    # 地域の列の見出しは単位に合わせる。医療機関の単位には所在地の列が入る
    koso = doc["views"]["koso_kuiki"]
    assert [c["label"] for c in koso["columns"][:2]] == ["構想区域コード", "構想区域名"]
    fac = [c["name"] for c in doc["views"]["facility"]["columns"]]
    assert fac[:3] == ["area_code", "area_name", "od_facility_code"] and "municipality_name" in fac
    # CSV：初期表示の単位は <id>.csv、ほかの単位は <id>.<単位>.csv
    assert koso["csv"] == "results/recovery_bed_share.csv"
    assert doc["views"]["facility"]["csv"] == "results/recovery_bed_share.facility.csv"
    assert (tmp_path / "recovery_bed_share.csv").read_bytes().startswith(b"\xef\xbb\xbf")
    assert (tmp_path / "recovery_bed_share.secondary_medical_area.csv").exists()


def test_pooled_values_are_sums_of_numerator_and_denominator(tmp_path):
    doc = _export(tmp_path, "recovery_bed_share")
    v = doc["views"]["koso_kuiki"]
    names = [c["name"] for c in v["columns"]]
    rows = [dict(zip(names, r, strict=True)) for r in v["rows"]]
    hk = [r for r in rows if r["area_code"].startswith("01")]
    num = sum(r["beds_recovery"] for r in hk)
    den = sum(r["beds_active"] for r in hk)
    st = v["stats"]["recovery_share_pct"]
    assert st["by_pref"]["01"]["name"] == "北海道"
    assert st["by_pref"]["01"]["numerator_sum"] == num
    assert st["by_pref"]["01"]["pooled"] == pytest.approx(num / den * 100, abs=1e-3)
    assert st["national"]["numerator_sum"] == sum(r["beds_recovery"] for r in rows)
    assert st["summary"]["n"] == len(rows)
    # 実数（分子）の計は合計。医療機関の単位でも全国計は同じ
    assert [m["kind"] for m in v["measures"]] == ["rate", "count"]
    assert [m["label"] for m in v["measures"]] == ["割合", "実数"]
    cnt = v["stats"]["beds_recovery"]
    assert cnt["national"]["pooled"] == sum(r["beds_recovery"] for r in rows)
    assert cnt["by_pref"]["43"]["pooled"] == sum(r["beds_recovery"] for r in rows if r["area_code"].startswith("43"))
    fac = doc["views"]["facility"]["stats"]["recovery_share_pct"]["national"]
    assert fac["numerator_sum"] == st["national"]["numerator_sum"] and fac["pooled"] == st["national"]["pooled"]


def test_measure_labels_follow_the_denominator(tmp_path):
    doc = _export(tmp_path, "hospitals_per_100k")
    v = doc["views"]["municipality"]
    assert [(m["column"], m["label"]) for m in v["measures"]] == [("hospitals_per_100k", "人口あたり"), ("hospitals", "実数")]
    assert v["measures"][1]["digits"] == 0 and v["measures"][1]["unit"] == "施設"
    assert doc["views"]["prefecture"]["stats"]["hospitals"]["national"]["pooled"] == v["stats"]["hospitals"]["national"]["pooled"]


def test_sample_results_cannot_go_to_site(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="合成サンプル"):
        results.export("recovery_bed_share", sample=True)
    _export(tmp_path, "recovery_bed_share")
    res = results.check(tmp_path)
    assert any("合成サンプル" in e for e in res.errors)


def test_check_rejects_old_format(tmp_path):
    _export(tmp_path, "homecare_offices_per_65plus")
    p = tmp_path / "homecare_offices_per_65plus.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    p.write_text(json.dumps({**doc, "format": 1}, ensure_ascii=False), encoding="utf-8")
    assert any("format 1" in e for e in results.check(tmp_path).errors)


def test_check_reports_stale_results(tmp_path):
    _export(tmp_path, "homecare_offices_per_65plus")
    p = tmp_path / "homecare_offices_per_65plus.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    doc["card_version"] = "0.0.1"
    doc["script_sha256"] = "0" * 64
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    warnings = results.check(tmp_path).warnings
    assert any("v0.0.1" in w for w in warnings)
    assert any("計算スクリプトが" in w for w in warnings)


def test_card_must_list_every_result_column(tmp_path, monkeypatch):
    card = specs.load_card("recovery_bed_share")
    card["output"]["columns"] = card["output"]["columns"][:-1]
    monkeypatch.setattr(specs, "load_card", lambda cid: card)
    with pytest.raises(ValueError, match="output.columns"):
        results.build("recovery_bed_share", sample=True)


def test_published_results_pass_check():
    """リポジトリに入っている site/results/ はエラーなし（CIで毎回確かめる）。"""
    if not (paths.SITE / "results").exists():
        pytest.skip("site/results がまだありません")
    assert results.check().errors == []


def _trend(monkeypatch, time_stat=None):
    """推移を持つ指標（output.time）の合成の例。年度×構想区域の分子・分母と値。"""
    import pandas as pd

    nan = float("nan")
    rows = [
        # 年度, 区域, 名前, 分子, 分母（値＝分子÷分母。4302 はどの年度も値がない）
        ("FY2022", "4312", "熊本A", 2, 2), ("FY2022", "4301", "熊本B", 3, 1), ("FY2022", "1201", "千葉A", 4, 2),
        ("FY2023", "4312", "熊本A", 0, 1), ("FY2023", "4301", "熊本B", 2, 2), ("FY2023", "1201", "千葉A", 1, 1),
        ("FY2024", "4312", "熊本A", 5, 2), ("FY2024", "4301", "熊本B", 1, 1), ("FY2024", "1201", "千葉A", 6, 2),
        ("FY2022", "4302", "熊本C", nan, nan), ("FY2023", "4302", "熊本C", nan, nan), ("FY2024", "4302", "熊本C", nan, nan),
    ]
    df = pd.DataFrame(rows, columns=["fiscal_year", "koso_kuiki_code", "koso_kuiki_name", "num", "den"])
    df["value"] = df["num"] / df["den"]
    out = {
        "area_code": "koso_kuiki_code", "area_name": "koso_kuiki_name", "value": "value",
        "numerator": "num", "denominator": "den", "scale": 1, "digits": 1, "time": "fiscal_year",
        "columns": [{"name": c, "label": c} for c in df.columns],
    }
    if time_stat:
        out["time_stat"] = time_stat
    card = {"id": "trend_example", "name": "推移の例", "version": "0.1.0", "unit_of_analysis": "koso_kuiki",
            "script": "indicators/recovery_bed_share.py", "output": out}
    real = specs.load_card
    monkeypatch.setattr(specs, "load_card", lambda cid: card if cid == "trend_example" else real(cid))
    monkeypatch.setattr(results.runner, "execute", lambda cid, sample=False, **kw: (df.copy(), [], {}))


def test_time_series_for_trend_indicators(tmp_path, monkeypatch):
    # 推移を持つ指標：表は最新の年度、series は年度ごとの全国・都道府県・地域の値、CSV はすべての年度
    _trend(monkeypatch)
    doc = _export(tmp_path, "trend_example")["views"]["koso_kuiki"]
    names = [c["name"] for c in doc["columns"]]
    rows = [dict(zip(names, r, strict=True)) for r in doc["rows"]]
    assert {r["fiscal_year"] for r in rows} == {"FY2024"} and len(rows) == 4
    s = doc["series"]
    assert s["time_column"] == "fiscal_year" and s["times"] == ["FY2022", "FY2023", "FY2024"]
    assert s["kind"] == "pooled"  # 分子・分母があれば計
    assert s["national"] == [1.8, 0.75, 2.4]  # 9/5、3/4、12/5（値のない区域は除く）
    assert s["by_pref"]["43"] == [1.667, 0.667, 2.0]  # 5/3、2/3、6/3
    assert s["areas"]["4312"] == [1.0, 0.0, 2.5] and s["areas"]["4302"] == [None, None, None]
    import pandas as pd

    csv = pd.read_csv(tmp_path / "trend_example.csv", dtype=str)
    assert sorted(csv["fiscal_year"].unique()) == s["times"]


def test_time_series_mean(tmp_path, monkeypatch):
    # time_stat: mean のときは、全国・都道府県の線が値の平均になる
    _trend(monkeypatch, time_stat="mean")
    s = _export(tmp_path, "trend_example")["views"]["koso_kuiki"]["series"]
    assert s["kind"] == "mean"
    assert s["national"][-1] == pytest.approx(2.167)  # 2.5・1.0・3.0 の平均


def _hide(monkeypatch, card_id):
    """card_id のカードだけ、hidden_from_site が付いているものとして読む。"""
    real = specs.load_card
    monkeypatch.setattr(
        specs, "load_card", lambda cid: {**real(cid), "hidden_from_site": {"reason": "テスト"}} if cid == card_id else real(cid)
    )


def test_hidden_cards_stay_off_the_site(tmp_path, monkeypatch):
    _export(tmp_path, "homecare_offices_per_65plus")
    _hide(monkeypatch, "homecare_offices_per_65plus")
    res = results.check(tmp_path)
    # 結果を site/results に置いたままだと公開されるので、エラーにする
    assert any("hidden_from_site" in e for e in res.errors)
    # 引数なしの chiiki-od results でも作らず、結果がないことも注意しない
    assert "homecare_offices_per_65plus" not in results.exportable()
    assert not any(w.startswith("indicators/homecare_offices_per_65plus.yaml") for w in res.warnings)
