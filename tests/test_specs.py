"""データセット定義と指標カードがスキーマどおりか（CIで毎回確認）。"""

import shutil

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
            # 組（group）に入れた内訳の値も同じ（書かないと、人口あたりの値の説明のまま出てしまう）
            if m.get("group") or m["kind"] in ("adjusted", "future", "area") or (m["kind"] == "count" and len(card["output"]["measures"]) > 2):
                n += 1
                for key in ("formula", "denominator_description", "why_this_denominator", "interpretation"):
                    assert m.get(key), f"{p.name}: {m['column']} に {key} がない"
                if m["kind"] != "count":
                    assert m.get("denominator_datasets") and m.get("denominator_as_of"), f"{p.name}: {m['column']}"
    assert n == 139  # 11指標 × 4 ＋ 内訳の値 57 ＋ 内訳を足した5指標の実数 ＋ 在宅医療の推移4指標の実数と内訳 33


def test_folded_japanese_lines_are_joined(tmp_path):
    # `>` で折り返した和文は、行の継ぎ目に半角スペースを入れずに読む（英数字との継ぎ目は残す）
    p = tmp_path / "x.yaml"
    p.write_text(
        "a: >\n"
        "  について、\n"
        "  どの場面で\n"
        "  reference/x.csv\n"
        "  で区を\n"
        "  まとめる（Ⅱ-６）。\n"
        "\n"
        "  次の段落\n"
        "b: 行の中の 空白は そのまま\n"
        "c: >-\n"
        "  ガイドライン\n"
        "  Ⅰ-３\n"
        "d: >\n"
        "  字下げの\n"
        "    深い行\n"
        "  があるとき\n",
        encoding="utf-8",
    )
    d = specs._load_yaml(p)
    assert d["a"] == "について、どの場面で reference/x.csv で区をまとめる（Ⅱ-６）。\n次の段落\n"
    assert d["b"] == "行の中の 空白は そのまま"
    assert d["c"] == "ガイドライン Ⅰ-３"  # Ⅰ は幅の決まらない文字なので詰めない
    # ここで扱わない書き方（字下げの深い行）は YAML の値のまま
    assert d["d"] == yaml.safe_load(p.read_text(encoding="utf-8"))["d"]


def test_card_texts_have_no_folding_spaces():
    # 指標カードと地域プロファイルの説明文に「、 」「。 」が残っていない（サイト・質問窓口・検索に渡る文）
    import re

    texts = []
    for p in specs.card_files():
        c = specs.load_card(p.stem)
        texts += [c.get(k) or "" for k in ("intent", "interpretation", "why_this_denominator", "unit_note")]
    for p in sorted(paths.ROOT.glob("profiles/*.yaml")):
        texts += [v for v in specs._load_yaml(p).values() if isinstance(v, str)]
    bad = [t[max(0, m.start() - 10) : m.end() + 10] for t in texts for m in re.finditer(r"[、。）」] ", t)]
    assert not bad, bad


def test_measures_may_share_a_kind_but_not_a_column(tmp_path, monkeypatch):
    # 同じ種類（kind）の値を2つ以上置ける。サイトは2つ目からを列名で選ぶので、列は重複できず、列名を kind の名前にはできない
    ind = tmp_path / "indicators"
    ind.mkdir()
    src = paths.INDICATORS / "acute_beds_per_100k.yaml"
    base = yaml.safe_load(src.read_text(encoding="utf-8"))
    extra = {"column": "beds_high_acute", "kind": "count"}
    shutil.copy(paths.INDICATORS / "acute_beds_per_100k.py", ind / "acute_beds_per_100k.py")
    monkeypatch.setattr(paths, "INDICATORS", ind)

    def errors(measures):
        card = {**base, "output": {**base["output"], "measures": [*base["output"]["measures"], *measures]}}
        (ind / src.name).write_text(yaml.safe_dump(card, allow_unicode=True), encoding="utf-8")
        return [e for e in specs.check_all().errors if "output.measures" in e]

    assert any(m["kind"] == "count" for m in base["output"]["measures"])
    assert errors([extra]) == []  # count が2つあってよい
    assert any("列（beds_high_acute）が重複" in e for e in errors([extra, extra]))


def test_every_site_indicator_has_exactly_one_theme():
    cards = {p.stem: specs.load_card(p.stem) for p in specs.card_files()}
    themes = specs.load_themes()
    assert themes and not specs._theme_errors(themes, cards)
    listed = [i for t in themes for i in t["indicators"]]
    assert sorted(listed) == sorted(c for c in cards if specs.on_site(cards[c]))


def test_theme_table_mistakes_are_reported():
    cards = {"a": {"id": "a"}, "b": {"id": "b"}, "h": {"id": "h", "hidden_from_site": {"reason": "テスト"}}}
    ok = [{"id": "x", "title": "X", "indicators": ["a"]}, {"id": "y", "title": "Y", "indicators": ["b"]}]
    assert specs._theme_errors(ok, cards) == []  # サイトに出さない指標は、分野になくてもよい
    missing = specs._theme_errors(ok[:1], cards)
    assert len(missing) == 1 and "b がどの分野にも入っていません" in missing[0]
    twice = specs._theme_errors([ok[0], {"id": "y", "title": "Y", "indicators": ["b", "a"]}], cards)
    assert len(twice) == 1 and "両方にあります" in twice[0]
    unknown = specs._theme_errors([ok[0], {"id": "y", "title": "Y", "indicators": ["b", "zzz"]}], cards)
    assert len(unknown) == 1 and "zzz は indicators/ にありません" in unknown[0]
    same_id = specs._theme_errors([ok[0], {"id": "x", "title": "Y", "indicators": ["b"]}], cards)
    assert len(same_id) == 1 and "重複" in same_id[0]


def test_readme_indicator_table_uses_site_themes():
    """README の「指標の一覧」の分野は、サイトの分野（indicators/_themes.yaml）と同じ名前・同じ順。"""
    import re

    themes = specs.load_themes()
    title = {i: t["title"] for t in themes for i in t["indicators"]}
    order = [t["title"] for t in themes]
    rows = [ln for ln in (paths.ROOT / "README.md").read_text(encoding="utf-8").splitlines()
            if ln.startswith("| ") and "indicators/" in ln]
    seen = []
    for ln in rows:
        field = ln.split("|")[1].strip()
        ids = re.findall(r"indicators/([a-z0-9_]+)\.yaml", ln)
        assert {title[i] for i in ids} == {field}, ln[:60]
        seen.append(field)
    assert seen == sorted(seen, key=order.index)
    listed = {i for ln in rows for i in re.findall(r"indicators/([a-z0-9_]+)\.yaml", ln)}
    assert listed == set(title)


def test_reviewed_status_needs_a_review_by_someone_else():
    base = {"status": "reviewed", "version": "0.2.1", "authors": [{"name": "作成者"}]}
    ok = {"by": "確認者", "date": "2027-01-15", "version": "0.2.0", "checked": "熊本県で検算"}
    assert specs._review_errors({**base, "status": "draft"}) == []
    assert specs._review_errors({**base, "reviews": [ok]}) == []  # パッチ番号が違うだけなら、計算は同じ
    assert "確認の記録（reviews）がありません" in specs._review_errors(base)[0]
    old = specs._review_errors({**base, "reviews": [{**ok, "version": "0.1.0"}]})
    assert len(old) == 1 and "計算が同じ版の確認の記録がありません" in old[0]
    own = specs._review_errors({**base, "reviews": [{**ok, "by": "作成者"}]})
    assert any("作成者です" in e for e in own) and any("確認の記録がありません" in e for e in own)
