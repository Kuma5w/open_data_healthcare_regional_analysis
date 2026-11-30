"""データセット定義と指標カードがスキーマどおりか（CIで毎回確認）。"""

import yaml

from chiiki_od import paths, specs


def test_all_specs_valid():
    res = specs.check_all()
    assert res.ok, "\n".join(res.errors)


def test_template_matches_schema_shape():
    # テンプレートも、値を埋めればスキーマを満たす形になっていること
    with open(paths.INDICATORS / "_template.yaml", encoding="utf-8") as f:
        tpl = yaml.safe_load(f)
    tpl["script"] = "indicators/example_indicator.py"
    errors = specs._schema_errors(tpl, "indicator_card.schema.json", "_template.yaml")
    assert not errors, "\n".join(errors)


def test_dataset_template_matches_schema():
    # データセット定義のひな形も、そのままでスキーマを満たすこと（docs/data_conversion.md から案内している）
    with open(paths.DATASETS / "_template.yaml", encoding="utf-8") as f:
        tpl = yaml.safe_load(f)
    errors = specs._schema_errors(tpl, "dataset.schema.json", "datasets/_template.yaml")
    assert not errors, "\n".join(errors)
    assert tpl["id"] == tpl["output"]


def test_measure_denominator_datasets_must_exist(tmp_path, monkeypatch):
    # 値の種類ごとの分母のデータ（denominator_datasets）が datasets/ にないとエラー
    import shutil

    ind = tmp_path / "indicators"
    ind.mkdir()
    src = paths.INDICATORS / "hospitals_per_100k.yaml"
    card = yaml.safe_load(src.read_text(encoding="utf-8"))
    card["output"]["measures"][2]["denominator_datasets"] = ["no_such_dataset"]
    (ind / src.name).write_text(yaml.safe_dump(card, allow_unicode=True), encoding="utf-8")
    shutil.copy(paths.INDICATORS / "hospitals_per_100k.py", ind / "hospitals_per_100k.py")
    monkeypatch.setattr(paths, "INDICATORS", ind)
    res = specs.check_all()
    assert any("denominator_datasets 'no_such_dataset'" in e for e in res.errors), res.errors


def test_measure_texts_cover_every_switchable_value():
    # 年齢調整などを切り替えられる指標は、実数・年齢調整・2040年・可住地面積のそれぞれに、
    # 計算式・分母・なぜこの分母か・読み方が書いてある（サイトで値を切り替えたときに差し替える）
    n = 0
    for p in specs.card_files():
        card = yaml.safe_load(p.read_text(encoding="utf-8"))
        for m in (card.get("output") or {}).get("measures") or []:
            if m["kind"] in ("adjusted", "future", "area") or (m["kind"] == "count" and len(card["output"]["measures"]) > 2):
                n += 1
                for key in ("formula", "denominator_description", "why_this_denominator", "interpretation"):
                    assert m.get(key), f"{p.name}: {m['column']} に {key} がない"
                if m["kind"] != "count":
                    assert m.get("denominator_datasets") and m.get("denominator_as_of"), f"{p.name}: {m['column']}"
    assert n == 44  # 11指標 × 4
