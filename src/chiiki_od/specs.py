"""データセット定義（datasets/*.yaml）と指標カード（indicators/*.yaml）の読み込みと検証。"""

from __future__ import annotations

import json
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


def _load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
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
    return res
