"""データセット定義（datasets/*.yaml）と指標カード（indicators/*.yaml）の読み込みと検証。"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

from . import paths


@cache
def _validator(name: str) -> Draft202012Validator:
    with open(paths.SCHEMAS / name, encoding="utf-8") as f:
        return Draft202012Validator(json.load(f))


def _wide(ch: str) -> bool:
    return unicodedata.east_asian_width(ch) in ("W", "F")


def _fold_sep(prev: str, nxt: str) -> str:
    """折り返した2行の継ぎ目に入れる文字。和文どうし、和文の句読点・括弧の前後は詰める。"""
    a, b = prev[-1], nxt[0]
    if (_wide(a) and _wide(b)) or any(_wide(c) and unicodedata.category(c)[0] == "P" for c in (a, b)):
        return ""
    return " "


def unfold_japanese(node: yaml.ScalarNode, value: str) -> str:
    """折り返しの文（`>`）で、行の継ぎ目に入る半角スペースのうち和文の間のものを除く。

    YAML の `>` は改行を半角スペースにするので、和文を折り返して書くと「について、 どの」のようになる。
    元の行から組み立て直し、継ぎ目をすべて半角スペースにしたものが YAML の読んだ値と同じときだけ置き換える
    （字下げの深い行など、ここで扱わない書き方のときは YAML の値のまま）。
    """
    buf = node.start_mark.buffer
    if node.style != ">" or buf is None:
        return value
    raw = buf[node.start_mark.index : node.end_mark.index].replace("\0", "")
    lines = raw.split("\n")[1:]
    body = [ln for ln in lines if ln.strip()]
    if not body:
        return value
    indent = len(body[0]) - len(body[0].lstrip(" "))
    if any(len(ln) - len(ln.lstrip(" ")) != indent for ln in body):
        return value
    as_yaml = ours = ""
    prev, blank = None, 0
    for ln in lines:
        if not ln.strip():
            blank += 1
            continue
        ln = ln[indent:]
        if prev is None or blank:
            as_yaml += "\n" * blank + ln
            ours += "\n" * blank + ln
        else:
            as_yaml += " " + ln
            ours += _fold_sep(prev, ln) + ln
        prev, blank = ln, 0
    rest = value[len(as_yaml) :]
    if not value.startswith(as_yaml) or rest.strip("\n"):
        return value
    return ours + rest


class _Loader(yaml.SafeLoader):
    def construct_scalar(self, node):
        value = super().construct_scalar(node)
        return unfold_japanese(node, value) if isinstance(node, yaml.ScalarNode) else value


def _load_yaml(path: Path) -> dict:
    data = yaml.load(path.read_text(encoding="utf-8"), Loader=_Loader)  # _Loader は SafeLoader を継いだもの
    if not isinstance(data, dict):
        raise ValueError(f"{path}: YAMLの中身が辞書ではありません")
    return data


def _schema_errors(data: dict, schema: str, where: str) -> list[str]:
    errs = []
    for e in sorted(_validator(schema).iter_errors(data), key=lambda e: list(e.path)):
        loc = "/".join(str(p) for p in e.path) or "(全体)"
        errs.append(f"{where}: {loc}: {e.message}")
    return errs


# ---- データセット ---------------------------------------------------------

def dataset_files() -> list[Path]:
    return sorted(p for p in paths.DATASETS.glob("*.yaml") if not p.name.startswith("_"))


def load_dataset(dataset_id: str) -> dict:
    path = paths.DATASETS / f"{dataset_id}.yaml"
    if not path.exists():
        known = ", ".join(p.stem for p in dataset_files())
        raise FileNotFoundError(f"データセット {dataset_id!r} がありません。登録済み: {known}")
    return _load_yaml(path)


# ---- 指標カード -----------------------------------------------------------

def card_files() -> list[Path]:
    return sorted(p for p in paths.INDICATORS.glob("*.yaml") if not p.name.startswith("_"))


def load_card(card_id: str) -> dict:
    return _load_yaml(paths.INDICATORS / f"{card_id}.yaml")


THEMES_FILE = "_themes.yaml"


def load_themes() -> list[dict]:
    """指標の分野（indicators/_themes.yaml）。サイトの指標の一覧を分野ごとにまとめるための表。"""
    path = paths.INDICATORS / THEMES_FILE
    if not path.exists():
        return []
    return [
        {"id": t["id"], "title": t["title"], "indicators": list(t.get("indicators") or [])}
        for t in _load_yaml(path).get("themes") or []
    ]


def _theme_errors(themes: list[dict], cards: dict[str, dict]) -> list[str]:
    """分野の表と指標カードの食い違い。サイトに出す指標は、ちょうど1つの分野に入れる。"""
    where = f"indicators/{THEMES_FILE}"
    errs = []
    ids = [t["id"] for t in themes]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        errs.append(f"{where}: 分野の id {dup} が重複しています")
    seen: dict[str, str] = {}
    for t in themes:
        for cid in t["indicators"]:
            if cid not in cards:
                errs.append(f"{where}: 分野「{t['title']}」の {cid} は indicators/ にありません")
            elif cid in seen:
                errs.append(f"{where}: {cid} が分野「{seen[cid]}」と「{t['title']}」の両方にあります")
            seen[cid] = t["title"]
    for cid, c in sorted(cards.items()):
        if on_site(c) and cid not in seen:
            errs.append(f"{where}: {cid} がどの分野にも入っていません（当てはまる分野の indicators に足してください）")
    return errs


def _review_errors(card: dict) -> list[str]:
    """status: reviewed の条件（CONTRIBUTING.md の「草案からレビュー済みへ」）。

    作成者以外による確認の記録（reviews）が1件以上あり、そのうち1件は、いまの版と計算が同じ版（マイナー番号まで同じ）のもの。
    計算が変わる変更（マイナー番号を上げる変更）をしたら、status を draft に戻すか、確認し直して記録を足す。
    """
    if card.get("status") != "reviewed":
        return []
    reviews = card.get("reviews") or []
    if not reviews:
        return ["status が reviewed ですが、確認の記録（reviews）がありません"]
    authors = {a.get("name") for a in card.get("authors") or []}
    errs = [f"reviews の {r.get('by')} は作成者です（確認は作成者以外が行う）" for r in reviews if r.get("by") in authors]
    minor = lambda v: str(v).split(".")[:2]  # noqa: E731
    if not any(minor(r.get("version")) == minor(card.get("version")) and r.get("by") not in authors for r in reviews):
        errs.append(f"status が reviewed ですが、いまの版（{card.get('version')}）と計算が同じ版の確認の記録がありません"
                    "（計算を変えたら draft に戻すか、確認し直して reviews に足す）")
    return errs


MEASURE_KINDS = {"rate", "count", "value", "adjusted", "future", "area"}


def on_site(card: dict) -> bool:
    """サイトに出す指標か。カードに hidden_from_site があれば、カタログ・結果・質問窓口から外す。"""
    return not card.get("hidden_from_site")


def units(card: dict) -> list[str]:
    """サイトで切り替えられる集計単位（先頭が初期表示）。output.units がなければ unit_of_analysis だけ。"""
    return list((card.get("output") or {}).get("units") or [card["unit_of_analysis"]])


def multi_unit(card: dict) -> bool:
    """output.units を書いたカードか（計算スクリプトの compute が引数 unit を受け取る）。"""
    return bool((card.get("output") or {}).get("units"))


def _unit_errors(c: dict, where: str) -> list[str]:
    """output.units・unit_columns・measures の食い違い。"""
    out = c.get("output") or {}
    errs = []
    names = {col["name"] for col in out.get("columns", [])}
    if out.get("units"):
        if out["units"][0] != c.get("unit_of_analysis"):
            errs.append(f"{where}: output.units の先頭（{out['units'][0]}）を unit_of_analysis と同じにしてください")
        if out.get("area_code") != "area_code" or out.get("area_name") != "area_name":
            errs.append(f"{where}: output.units を書くときは、地域の列を area_code・area_name にしてください")
    for u in out.get("unit_columns") or {}:
        if u not in units(c):
            errs.append(f"{where}: output.unit_columns の {u} が output.units にありません")
    extra = {col["name"] for cols in (out.get("unit_columns") or {}).values() for col in cols}
    for m in out.get("measures") or []:
        if m.get("units") and (bad := [u for u in m["units"] if u not in units(c)]):
            errs.append(f"{where}: output.measures の units（{', '.join(bad)}）が output.units にありません")
        if m["column"] not in names | extra:
            errs.append(f"{where}: output.measures の列 {m['column']} が output.columns にありません")
        if m["kind"] == "rate" and not all(m.get(k) or out.get(k) for k in ("numerator", "denominator", "scale")):
            errs.append(f"{where}: output.measures の rate には output.numerator・denominator・scale が要ります")
        if m["kind"] in ("adjusted", "future", "area"):
            if not all(m.get(k) for k in ("numerator", "denominator", "scale")):
                errs.append(f"{where}: output.measures の {m['kind']}（{m['column']}）には numerator・denominator・scale が要ります")
            for k in ("numerator", "denominator"):
                if m.get(k) and m[k] not in names | extra:
                    errs.append(f"{where}: output.measures の {k}（{m[k]}）が output.columns にありません")
    # 同じ種類（kind）の値を2つ以上置ける（機能区分別の稼働率など）。サイトは、その種類で最初の値を kind で、2つ目からは列名で選ぶ。
    # だから列は重複できず、列名を kind の名前（rate・count など）にはできない
    cols = [m["column"] for m in out.get("measures") or []]
    if (dup := sorted({x for x in cols if cols.count(x) > 1})):
        errs.append(f"{where}: output.measures の列（{', '.join(dup)}）が重複しています（1つの列は1つの値の種類にする）")
    if (bad := sorted(set(cols) & MEASURE_KINDS)):
        errs.append(f"{where}: output.measures の列名（{', '.join(bad)}）は、値の種類の名前と同じなので使えません")
    if out.get("measures"):
        for u in units(c):
            if not any(not m.get("units") or u in m["units"] for m in out["measures"]):
                errs.append(f"{where}: 集計単位 {u} に出す値の種類（output.measures）がありません")
    return errs


@dataclass
class CheckResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def check_all() -> CheckResult:
    """全データセット定義と全指標カードを検証する（CIで毎回実行）。"""
    res = CheckResult()
    dataset_ids = set()
    for p in dataset_files():
        d = _load_yaml(p)
        res.errors += _schema_errors(d, "dataset.schema.json", f"datasets/{p.name}")
        if d.get("id") != p.stem:
            res.errors.append(f"datasets/{p.name}: id ({d.get('id')}) がファイル名と一致しません")
        if d.get("verified") is False:
            res.warnings.append(f"datasets/{p.name}: 実ファイルでの列構成の確認が済んでいません")
        dataset_ids.add(p.stem)

    card_ids = {p.stem for p in card_files()}
    try:
        res.errors += _theme_errors(load_themes(), {p.stem: _load_yaml(p) for p in card_files()})
    except (KeyError, TypeError, AttributeError) as e:
        res.errors.append(f"indicators/{THEMES_FILE}: themes の書き方が違います（id・title・indicators が要ります）: {e!r}")
    former: dict[str, str] = {}
    for p in card_files():
        c = _load_yaml(p)
        where = f"indicators/{p.name}"
        res.errors += _schema_errors(c, "indicator_card.schema.json", where)
        res.errors += _unit_errors(c, where)
        for f in c.get("formerly") or []:
            if f["id"] in card_ids:
                res.errors.append(f"{where}: formerly の {f['id']} は、いまもある指標のidです")
            elif f["id"] in former:
                res.errors.append(f"{where}: formerly の {f['id']} は indicators/{former[f['id']]}.yaml にもあります")
            former[f["id"]] = p.stem
            if f.get("unit") and f["unit"] not in units(c):
                res.errors.append(f"{where}: formerly の単位 {f['unit']} が output.units にありません")
        if c.get("id") != p.stem:
            res.errors.append(f"{where}: id ({c.get('id')}) がファイル名と一致しません")
        script = c.get("script")
        if script and not (paths.ROOT / script).exists():
            res.errors.append(f"{where}: script {script} が見つかりません")
        for part in ("numerator", "denominator"):
            ds = (c.get(part) or {}).get("dataset")
            if ds and ds not in dataset_ids:
                res.errors.append(f"{where}: {part}.dataset {ds!r} が datasets/ にありません")
        for ds in c.get("datasets") or []:
            if ds not in dataset_ids:
                res.errors.append(f"{where}: datasets の {ds!r} が datasets/ にありません")
        for m in (c.get("output") or {}).get("measures") or []:
            for ds in m.get("denominator_datasets") or []:
                if ds not in dataset_ids:
                    res.errors.append(f"{where}: output.measures（{m.get('column')}）の denominator_datasets {ds!r} が datasets/ にありません")
        for alt in c.get("alternatives") or []:
            if alt.get("id") not in card_ids:
                res.warnings.append(f"{where}: 代替指標 {alt.get('id')!r} はまだカードがありません（作成候補）")
        if c.get("status") == "draft":
            res.warnings.append(f"{where}: status が draft です（レビュー前）")
        res.errors += [f"{where}: {e}" for e in _review_errors(c)]
    return res
