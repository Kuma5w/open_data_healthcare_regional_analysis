"""地域プロファイル：1つの地域について、いまある指標の値をブロックに並べた1枚を作る。

定義は profiles/<id>.yaml（どの指標のどの値を、どのブロックに並べるか。まだない項目は planned）。
値は site/results/ の結果のファイルから取り出す（元データは要らない）。

- measure：指標の値の種類。地域の値・全国計・都道府県計・全国比・ファネルの位置を、結果のファイルからそのまま写す。
  値のもとになった実数（分子・分母）と、全国並みの数・差も写す（parts：both＝分子 ÷ 分母、numerator＝分子だけを画面に出す）
- column / columns：結果の表の実数の列（複数なら足す）。全国計・都道府県計は地域の値の合計
- ratio：2つの列の合計の比（65歳以上の割合など）。地域・都道府県計・全国とも、分子と分母をそれぞれ合計してから割る
- group：地域類型（二次医療圏・構想区域だけ）
- units：項目を出す単位を限るとき（急性期拠点機能の目安は構想区域・二次医療圏だけ）。書かなければすべての単位

書き出すもの：site/profiles/<id>.json と、単位ごとの CSV（site/profiles/<id>.<単位>.csv）。
サイトはこのファイルを表示するだけで、新しい数値は作らない。
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pandas as pd

from . import codes, manifest, paths, results, specs

FORMAT = 1
UNITS = ("municipality", "secondary_medical_area", "koso_kuiki", "prefecture")


def profile_files() -> list[Path]:
    return sorted(p for p in paths.PROFILES.glob("*.yaml") if not p.name.startswith("_")) if paths.PROFILES.exists() else []


def load(profile_id: str) -> dict:
    path = paths.PROFILES / f"{profile_id}.yaml"
    if not path.exists():
        known = ", ".join(p.stem for p in profile_files())
        raise FileNotFoundError(f"プロファイル {profile_id!r} がありません。登録済み: {known}")
    return specs._load_yaml(path)


def profiles_dir() -> Path:
    return paths.SITE / "profiles"


def items(spec: dict) -> list[dict]:
    """ブロックの項目（same_as を除く）を、定義の順に。"""
    return [it for b in spec["blocks"] for it in b.get("items", []) if "same_as" not in it]


def kind(it: dict) -> str:
    for k in ("measure", "ratio", "group", "same_as"):
        if k in it:
            return k
    return "column"


def _refs(it: dict) -> list[tuple[str, str]]:
    """項目が使う（指標, 列）の組。"""
    k = kind(it)
    if k == "measure":
        return [(it["source"], it["measure"])]
    if k == "column":
        return [(it["source"], c) for c in (it.get("columns") or [it["column"]])]
    if k == "ratio":
        return [tuple(it["ratio"][p].split(".", 1)) for p in ("numerator", "denominator")]
    return []


def sources(spec: dict, unit: str | None = None) -> list[str]:
    """項目が値を取る指標。unit を渡すと、その単位に出す項目の指標だけ（units で単位を限った項目は、ほかの単位では読まない）。"""
    ids = [spec["areas_from"]]
    for it in items(spec):
        if unit is not None and unit not in it.get("units", UNITS):
            continue
        ids += [i for i, _ in _refs(it)]
    return list(dict.fromkeys(ids))


def errors(spec: dict, where: str, card_ids: set[str] | None = None) -> list[str]:
    """定義の食い違い（chiiki-od check が呼ぶ）。"""
    errs = []
    for f in ("id", "version", "status", "name", "intent", "areas_from", "units", "blocks"):
        if not spec.get(f):
            errs.append(f"{where}: {f} がありません")
    if errs:
        return errs
    for u in spec["units"]:
        if u not in UNITS:
            errs.append(f"{where}: units の {u!r} は使えません（{', '.join(UNITS)}）")
    keys: dict[str, str] = {}
    for b in spec["blocks"]:
        for f in ("id", "title", "question"):
            if not b.get(f):
                errs.append(f"{where}: ブロック {b.get('id', '?')} に {f} がありません")
        for it in b.get("items", []):
            key, k = it.get("key"), kind(it)
            if not key:
                errs.append(f"{where}: ブロック {b.get('id')} に key のない項目があります")
                continue
            if k == "same_as":
                continue
            if key in keys:
                errs.append(f"{where}: key {key!r} がブロック {keys[key]} と {b['id']} にあります（再掲は same_as を使う）")
            keys[key] = b["id"]
            if "parts" in it and (k != "measure" or it["parts"] not in ("both", "numerator")):
                errs.append(f"{where}: {key} の parts は、measure の項目に both（分子 ÷ 分母）か numerator（分子だけ）で書きます")
            if "units" in it and (not it["units"] or set(it["units"]) - set(spec["units"])):
                errs.append(f"{where}: {key} の units は、定義の units（{', '.join(spec['units'])}）の中から選びます")
            if "print" in it and it["print"] is not False:
                errs.append(f"{where}: {key} の print は、印刷に出さないときだけ false と書きます")
            if k != "measure" and not it.get("label"):
                errs.append(f"{where}: {key} に label がありません")
            if k == "ratio" and any("." not in str(it["ratio"].get(p, "")) for p in ("numerator", "denominator")):
                errs.append(f"{where}: {key} の ratio は「指標id.列名」で書きます")
            for ind, _ in _refs(it) if not (k == "ratio" and errs) else []:
                if card_ids is not None and ind not in card_ids:
                    errs.append(f"{where}: {key} の指標 {ind!r} が indicators/ にありません")
        for pl in b.get("planned", []):
            if not pl.get("name") or not pl.get("needs"):
                errs.append(f"{where}: ブロック {b.get('id')} の planned には name と needs を書きます")
    for k in spec.get("overview", []):
        if k not in keys:
            errs.append(f"{where}: overview の {k!r} が項目にありません")
    for b in spec["blocks"]:
        for it in b.get("items", []):
            if kind(it) == "same_as" and it["same_as"] not in keys:
                errs.append(f"{where}: same_as の {it['same_as']!r} がありません")
    return errs


def _round(x, digits: int):
    if x is None or pd.isna(x):
        return None
    v = round(float(x), digits)
    return int(v) if digits <= 0 else v


def _div(n, d, scale: float, digits: int):
    if n is None or d is None or pd.isna(n) or pd.isna(d) or float(d) == 0:
        return None
    return _round(float(n) / float(d) * scale, digits)


def _frame(view: dict) -> pd.DataFrame:
    df = pd.DataFrame(view["rows"], columns=[c["name"] for c in view["columns"]])
    return df.set_index(df.columns[0], drop=False)


def _membership(codes5: list[str]) -> dict[str, dict[str, list[str]]]:
    """市区町村（政令市は市）→ 属する構想区域・二次医療圏。区がいくつかの区域に分かれる市は複数になる。"""
    known = set(codes5)
    out: dict[str, dict[str, list[str]]] = {"koso_kuiki": {}, "secondary_medical_area": {}}
    with open(paths.REFERENCE / "koso_kuiki.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            c = r["municipality_code5"]
            c = c if c in known else codes.ward_to_city(c)
            if c not in known:
                continue
            for unit, col in (("koso_kuiki", "koso_kuiki_code"), ("secondary_medical_area", "secondary_area_code")):
                lst = out[unit].setdefault(c, [])
                if r[col] not in lst:
                    lst.append(r[col])
    return out


def _unit_view(spec: dict, unit: str, docs: dict[str, dict]) -> tuple[dict, pd.DataFrame]:
    """1つの単位の表（地域 × 項目）と、全国計・都道府県計・全国比・ファネルの位置。"""
    views = {}
    for ind in sources(spec, unit):
        v = (docs[ind].get("views") or {}).get(unit)
        if v is None:
            raise ValueError(f"{ind} の結果に単位 {unit} がありません")
        views[ind] = v
    frames = {ind: _frame(v) for ind, v in views.items()}
    base = frames[spec["areas_from"]]
    area_codes = list(base.index)
    pref = pd.Series([c[:2] for c in area_codes], index=area_codes)
    prefs = sorted(pref.unique())
    table = {"area_code": area_codes, "area_name": list(base.iloc[:, 1])}  # CSV の列（定義の順）

    def col(ref: tuple[str, str]) -> pd.Series:
        ind, c = ref
        if c not in frames[ind].columns:
            raise ValueError(f"{ind} の結果（{unit}）に列 {c} がありません")
        return pd.to_numeric(frames[ind][c], errors="coerce").reindex(area_codes)

    def sums(s: pd.Series, digits: int):
        return _round(s.sum(min_count=1), digits), {p: _round(s[pref == p].sum(min_count=1), digits) for p in prefs}

    meta, values, national, by_pref, ratio, flags, parts = [], {}, {}, {p: {} for p in prefs}, {}, {}, {}
    groups = (views[spec["areas_from"]].get("groups") or {}).get("area_type")
    for it in items(spec):
        key, k = it["key"], kind(it)
        if unit not in it.get("units", UNITS):
            continue  # この単位では出さない項目（急性期拠点機能の目安は構想区域・二次医療圏だけ など）
        m = {"key": key, "kind": k, "label": it.get("label"), "unit": it.get("unit"), "digits": it.get("digits", 0), "note": it.get("note")}
        if k == "group":
            if not groups:
                continue  # この単位には地域類型がない
            of = groups["of"]
            values[key] = [groups["labels"].get(of.get(c)) for c in area_codes]
            m.update(rule=groups.get("rule"), basis=groups.get("basis"))
        elif k == "measure":
            ind, c = it["source"], it["measure"]
            ms = next((x for x in views[ind]["measures"] if x["column"] == c), None)
            if ms is None:
                raise ValueError(f"{ind} の結果（{unit}）に値の種類 {c} がありません")
            m.update(label=it.get("label") or ms.get("column_label") or ms.get("label"), unit=ms.get("unit"),
                     digits=ms.get("digits", 1), indicator=ind, measure=c, measure_kind=ms.get("kind"))
            s = col((ind, c))
            values[key] = [_round(x, m["digits"]) for x in s]
            st = views[ind]["stats"][c]
            national[key] = st["national"].get("pooled")
            for p in prefs:
                by_pref[p][key] = (st["by_pref"].get(p) or {}).get("pooled")
            # 値のもとになった実数（分子・分母）。人口の少ない地域では値が動きやすいので、実数を同じ行に出す
            out = docs[ind].get("output") or {}
            ncol, dcol = ms.get("numerator") or out.get("numerator"), ms.get("denominator") or out.get("denominator")
            cols = {x["name"]: x for x in views[ind]["columns"]}
            if ncol in cols and dcol in cols:
                dd = 0 if cols[dcol].get("type") == "integer" else 1
                m.update(numerator_unit=cols[ncol].get("unit"), denominator_label=cols[dcol].get("label"),
                         denominator_unit=cols[dcol].get("unit"), denominator_digits=dd, parts=it.get("parts", "both"))
                parts[key] = {
                    "numerator": [_round(x, 0) for x in col((ind, ncol))],
                    "denominator": [_round(x, dd) for x in col((ind, dcol))],
                }
            cmp = (views[ind].get("compare") or {}).get(c)
            if cmp:
                order = list(frames[ind].index)
                if key in parts:  # 全国並みの数（全国の計 × この地域の分母）と、実際の数との差。指標の結果の値
                    for name in ("expected", "diff"):
                        e = pd.Series(cmp["refs"]["national"][name], index=order).reindex(area_codes)
                        parts[key][name] = [None if pd.isna(x) else float(x) for x in e]
                r = pd.Series(cmp["refs"]["national"]["ratio"], index=order).reindex(area_codes)
                ratio[key] = [None if pd.isna(x) else float(x) for x in r]
                if cmp.get("funnel"):  # funnel: false の値の種類（推計人口の比など）にはない
                    pos = pd.Series(cmp["funnel"]["position"], index=order).reindex(area_codes)
                    wide = pd.Series(cmp["funnel"]["wide"], index=order).reindex(area_codes)
                    flags[key] = {
                        "position": [None if pd.isna(x) else int(x) for x in pos],
                        "wide": [bool(x) if pd.notna(x) else False for x in wide],
                        "phi": cmp["funnel"].get("phi"),
                    }
        elif k == "column":
            refs = _refs(it)
            s = sum((col(r) for r in refs[1:]), col(refs[0]))
            m.update(indicator=it["source"], columns=[c for _, c in refs])
            values[key] = [_round(x, m["digits"]) for x in s]
            national[key], bp = sums(s, m["digits"])
            for p in prefs:
                by_pref[p][key] = bp[p]
        elif k == "ratio":
            num, den = (col(r) for r in _refs(it))
            ok = num.notna() & den.notna()
            num, den = num.where(ok), den.where(ok)
            scale = float(it["ratio"].get("scale", 1))
            m.update(numerator=it["ratio"]["numerator"], denominator=it["ratio"]["denominator"], scale=scale)
            values[key] = [_div(n, d, scale, m["digits"]) for n, d in zip(num, den, strict=True)]
            national[key] = _div(num.sum(min_count=1), den.sum(min_count=1), scale, m["digits"])
            for p in prefs:
                by_pref[p][key] = _div(num[pref == p].sum(min_count=1), den[pref == p].sum(min_count=1), scale, m["digits"])
        meta.append({a: b for a, b in m.items() if b is not None})
        table[key] = values[key]
        if key in ratio:
            table[f"{key}__ratio"] = ratio[key]
        for name, vals in parts.get(key, {}).items():
            table[f"{key}__{name}"] = vals
    table = pd.DataFrame(table, index=area_codes)
    view = {
        "unit": unit,
        "codes": area_codes,
        "names": list(table["area_name"]),
        "items": meta,
        "national": national,
        "by_pref": by_pref,
        "values": values,
        "ratio": ratio,
        "flags": flags,
        "parts": parts,
    }
    return view, table


def build(profile_id: str, results_from: Path | None = None) -> tuple[dict, dict[str, pd.DataFrame]]:
    spec = load(profile_id)
    errs = errors(spec, f"profiles/{profile_id}.yaml")
    if errs:
        raise ValueError("\n".join(errs))
    d = Path(results_from) if results_from else results.results_dir()
    docs = {}
    for ind in sources(spec):
        p = d / f"{ind}.json"
        if not p.exists():
            raise FileNotFoundError(f"{ind} の結果（{p}）がありません。先に chiiki-od results {ind} を実行してください")
        docs[ind] = json.loads(p.read_text(encoding="utf-8"))
    views, tables = {}, {}
    for unit in spec["units"]:
        views[unit], tables[unit] = _unit_view(spec, unit, docs)
    doc = {
        "format": FORMAT,
        "profile": spec["id"],
        "name": spec["name"],
        "version": spec["version"],
        "status": spec["status"],
        "generated_at": manifest.now(),
        "short_description": " ".join(str(spec.get("short_description", "")).split()),
        "intent": " ".join(str(spec["intent"]).split()),
        "how_values_are_made": " ".join(str(spec.get("how_values_are_made", "")).split()),
        "caveats": spec.get("caveats", []),
        "units": spec["units"],
        "overview": spec.get("overview", []),
        "sources": [
            {"indicator": i, "name": docs[i].get("name"), "card_version": docs[i].get("card_version"), "generated_at": docs[i].get("generated_at")}
            for i in sources(spec)
        ],
        "blocks": [
            {
                "id": b["id"],
                "title": b["title"],
                "guideline": b.get("guideline"),
                "question": b["question"],
                "items": [{k: v for k, v in (("key", it.get("same_as", it["key"])), ("label", it.get("label") if "same_as" in it else None), ("note", it.get("note") if "same_as" in it else None)) if v}
                          | ({"print": False} if it.get("print") is False else {}) for it in b.get("items", [])],
                "planned": b.get("planned", []),
            }
            for b in spec["blocks"]
        ],
        "views": views,
    }
    if "municipality" in views:
        doc["membership"] = _membership(views["municipality"]["codes"])
    for unit in views:
        views[unit]["csv"] = f"profiles/{profile_id}.{unit}.csv"
    return doc, tables


def _dump(doc: dict) -> str:
    """見出しは読みやすく、地域ごとの並び（値・全国比・位置）は1項目1行で書く。"""
    head = json.loads(json.dumps(doc))
    compact = {}

    def hold(obj: dict, k: str, tag: str):
        if k in obj:
            compact[tag] = obj[k]
            obj[k] = tag

    for unit, v in head["views"].items():
        for k in ("codes", "names", "national"):
            hold(v, k, f"__{unit}_{k}__")
        for part in ("values", "ratio", "flags", "parts", "by_pref"):
            for key in list(v.get(part, {})):
                hold(v[part], key, f"__{unit}_{part}_{key}__")
    for unit, m in (head.get("membership") or {}).items():
        compact[f"__mem_{unit}__"] = m
        head["membership"][unit] = f"__mem_{unit}__"
    text = json.dumps(head, ensure_ascii=False, indent=1)
    for tag, part in compact.items():
        text = text.replace(f'"{tag}"', json.dumps(part, ensure_ascii=False, separators=(",", ":")))
    return text + "\n"


def _same(a: dict, b: dict) -> bool:
    return {k: v for k, v in a.items() if k != "generated_at"} == {k: v for k, v in b.items() if k != "generated_at"}


def export(profile_id: str, out_dir: Path | None = None, results_from: Path | None = None) -> Path:
    doc, tables = build(profile_id, results_from)
    d = Path(out_dir) if out_dir else profiles_dir()
    d.mkdir(parents=True, exist_ok=True)
    out = d / f"{profile_id}.json"
    # 中身が同じなら書き直さない（生成日時だけの差分を作らない）
    if not (out.exists() and _same(json.loads(out.read_text(encoding="utf-8")), json.loads(_dump(doc)))):
        out.write_text(_dump(doc), encoding="utf-8")
    for unit, t in tables.items():
        t.to_csv(d / f"{profile_id}.{unit}.csv", index=False, encoding="utf-8-sig", lineterminator="\n")
    return out


def status(spec: dict, doc: dict, results_from: Path | None = None) -> list[str]:
    """プロファイルの結果が、定義やいまの指標の結果より古くないか。"""
    msgs = []
    if doc.get("version") != spec.get("version"):
        msgs.append(f"定義の版（{spec.get('version')}）と結果の版（{doc.get('version')}）が違います")
    d = Path(results_from) if results_from else results.results_dir()
    for s in doc.get("sources", []):
        p = d / f"{s['indicator']}.json"
        if not p.exists():
            msgs.append(f"{s['indicator']} の結果がありません")
            continue
        cur = json.loads(p.read_text(encoding="utf-8"))
        if (cur.get("card_version"), cur.get("generated_at")) != (s.get("card_version"), s.get("generated_at")):
            msgs.append(f"{s['indicator']} の結果が、プロファイルを作ったあとに作り直されています")
    if set(sources(spec)) != {s["indicator"] for s in doc.get("sources", [])}:
        msgs.append("定義が使う指標と、結果に入っている指標が違います")
    return msgs


def index() -> list[dict]:
    """site/profiles/ にあるプロファイルの一覧（カタログに載せる）。"""
    out = []
    for p in profile_files():
        spec = load(p.stem)
        f = profiles_dir() / f"{p.stem}.json"
        if not f.exists():
            continue
        doc = json.loads(f.read_text(encoding="utf-8"))
        out.append({
            "id": spec["id"], "name": spec["name"], "version": spec["version"], "status": spec["status"],
            "path": f"profiles/{p.stem}.json", "units": doc.get("units"),
            "csv": {u: v.get("csv") for u, v in doc.get("views", {}).items()},
            "generated_at": doc.get("generated_at"), "stale": status(spec, doc),
        })
    return out


def check() -> specs.CheckResult:
    res = specs.CheckResult()
    card_ids = {p.stem for p in specs.card_files() if specs.on_site(specs.load_card(p.stem))}
    for p in profile_files():
        where = f"profiles/{p.name}"
        spec = specs._load_yaml(p)
        errs = errors(spec, where, card_ids)
        res.errors += errs
        if spec.get("id") != p.stem:
            res.errors.append(f"{where}: id ({spec.get('id')}) がファイル名と一致しません")
        if errs:
            continue
        f = profiles_dir() / f"{p.stem}.json"
        if not f.exists():
            res.warnings.append(f"{where}: 結果が site/profiles にありません（chiiki-od profile {p.stem}）")
            continue
        doc = json.loads(f.read_text(encoding="utf-8"))
        if doc.get("format") != FORMAT:
            res.errors.append(f"site/profiles/{f.name}: 形式が古い版です。chiiki-od profile {p.stem} で作り直してください")
            continue
        # 指標の結果を作り直したのにプロファイルが古いままだと、サイトで値が食い違う
        res.errors += [f"site/profiles/{f.name}: {m}（chiiki-od profile {p.stem} で作り直してください）" for m in status(spec, doc)]
        for unit, v in doc.get("views", {}).items():
            n = len(v.get("codes", []))
            if any(len(x) != n for x in v.get("values", {}).values()):
                res.errors.append(f"site/profiles/{f.name}: {unit} の値の数が地域の数と一致しません")
            if not (profiles_dir() / str(v.get("csv", "")).split("/")[-1]).exists():
                res.errors.append(f"site/profiles/{f.name}: 対になる CSV（{unit}）がありません")
        if spec.get("status") == "draft":
            res.warnings.append(f"{where}: status が draft です（レビュー前）")
    return res
