"""サイトとチャットボットが読むファイルの中身。"""

import json

from chiiki_od import catalog, paths, specs


def test_catalog_and_search_index(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "SITE", tmp_path)
    cat = catalog.build()
    ids = {c["id"] for c in cat["indicators"]}
    assert {"homecare_offices_per_65plus", "recovery_bed_share"} <= ids
    idx = json.loads((tmp_path / "search_index.json").read_text(encoding="utf-8"))["items"]
    docs = [x for x in idx if x["type"] == "doc"]
    cols = [x for x in idx if x["type"] == "col"]
    assert any(d["source"] == "docs/datasets/bed_function_report.md" for d in docs)
    assert any(d["source"] == "docs/site.md" for d in docs)
    # 列は項目名（見出しの最後の段）で検索できる
    m088 = next(c for c in cols if c["id"] == "col:bed_function_report_r7_form2_annual.m088")
    assert m088["item"] == "手術総数"
    # 都道府県名と、site/results にある結果の一覧
    assert cat["prefectures"]["43"] == "熊本県" and len(cat["prefectures"]) == 47
    for cid, r in cat["results"].items():
        assert cid in ids and r["path"] == f"results/{cid}.json"
    # 指標の分野（indicators/_themes.yaml）：サイトに出す指標が、ちょうど1つの分野に入っている
    assert sorted(i for t in cat["themes"] for i in t["indicators"]) == sorted(ids)
    assert all(t["id"] and t["title"] for t in cat["themes"])
    # 以前の指標id（カードの formerly）は、いまの指標と単位に読み替える
    assert cat["formerly"]["recovery_bed_share_koso"] == {"id": "recovery_bed_share", "unit": "koso_kuiki"}
    assert cat["formerly"]["hospitals_per_100k_koso"] == {"id": "hospitals_per_100k", "unit": "koso_kuiki"}


def test_hidden_cards_are_left_out_of_catalog(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "SITE", tmp_path)
    real = specs.load_card
    monkeypatch.setattr(
        specs,
        "load_card",
        lambda cid: {**real(cid), "hidden_from_site": {"reason": "テスト"}}
        if cid == "homecare_offices_per_65plus"
        else real(cid),
    )
    cat = catalog.build()
    ids = {c["id"] for c in cat["indicators"]}
    assert "homecare_offices_per_65plus" not in ids and "recovery_bed_share" in ids
    assert "homecare_offices_per_65plus" not in cat["results"]
    assert all("homecare_offices_per_65plus" not in t["indicators"] for t in cat["themes"])
