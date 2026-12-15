"""サイトの「結果を見る」が読むファイルを site/results/ に作る。

  site/results/<id>.json         集計単位ごとの表（views）。各単位に、結果の表（1行ずつ配列）、列の見出し、
                                 値の種類（measures）ごとの要約・都道府県計・全国計（stats）、注記。入力ファイルのハッシュ
  site/results/<id>.csv          初期表示の単位の表。列名は計算スクリプトのまま（UTF-8、BOM付き）
  site/results/<id>.<単位>.csv   ほかの単位の表（指標カードの output.units が2つ以上のとき）

数値はすべて Python（指標スクリプトの compute と、このモジュールの要約）が作る。
サイトは、ここで作った値の絞り込み・並べ替え・表示・ダウンロードだけを行う。
元データは公開リポジトリに入れないため、結果は手元の data/processed から作ってコミットする。
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import boundaries, codes, compare, demand, manifest, paths, runner, specs

FORMAT = 2
QUANTILES = {"min": 0.0, "p25": 0.25, "median": 0.5, "p75": 0.75, "max": 1.0}


def results_dir() -> Path:
    return paths.SITE / "results"


def script_hash(card: dict) -> str:
    """計算スクリプトのハッシュ（改行コードの違いは無視する）。結果を作った後にスクリプトが変わったかを見分ける。"""
    data = (paths.ROOT / card["script"]).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def _col_type(s: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(s):
        return "string"
    if pd.api.types.is_integer_dtype(s):
        return "integer"
    if pd.api.types.is_numeric_dtype(s):
        return "number"
    return "string"


def _cell(v):
    if v is None or v is pd.NA:
        return None
    if isinstance(v, (bool, np.bool_)):
        return str(bool(v))
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return None if math.isnan(v) else float(v)
    return str(v)


def _round(x, digits: int):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), digits)


def _summary(values: pd.Series, digits: int) -> dict:
    v = values.dropna().astype(float)
    out = {"n": int(len(v)), "n_missing": int(values.isna().sum())}
    if len(v):
        q = v.quantile(list(QUANTILES.values()))
        out |= {k: _round(q.iloc[i], digits) for i, k in enumerate(QUANTILES)}
    return out


RATIO_KINDS = ("rate", "adjusted", "future", "area")
KIND_LABELS = {"count": "実数", "value": "値", "adjusted": "年齢調整", "future": "2040年の需要あたり",
               "area": "可住地面積あたり"}


def _ratio_parts(m: dict, out: dict) -> tuple[str | None, str | None, float | None]:
    """比の値の種類の分子・分母・scale。値の種類に書いてなければ output のもの。"""
    return (m.get("numerator") or out.get("numerator"), m.get("denominator") or out.get("denominator"),
            m.get("scale") or out.get("scale"))


def _pooled(df: pd.DataFrame, out: dict, digits: int, measure: dict | None = None) -> dict:
    """都道府県計・全国計。

    比（rate・adjusted・future・area）：値のある行の分子・分母をそれぞれ合計し、scale を掛けた値。
    count（実数）：値のある行の合計。value：計を出さない（空の辞書）。
    measure を省略すると、output.value の値の種類（分子・分母・scale があれば rate）。
    """
    m = measure or _default_measures(out)[0]
    if m["kind"] == "count":
        rows = df[df[m["column"]].notna()]
        total = rows[m["column"]].sum()
        return {"numerator_sum": _cell(total), "pooled": _round(float(total), digits)}
    num, den, scale = _ratio_parts(m, out)
    if m["kind"] not in RATIO_KINDS or not (num and den and scale):
        return {}
    rows = df[df[m["column"]].notna()]
    n, d = float(rows[num].sum()), float(rows[den].sum())
    return {
        "numerator_sum": _cell(rows[num].sum()),
        "denominator_sum": _cell(rows[den].sum()),
        "pooled": _round(n / d * scale, digits) if d > 0 else None,
    }


def _default_measures(out: dict) -> list[dict]:
    """output.measures がないときの値の種類：value（分子・分母・scale があれば rate）と numerator（count）。"""
    rate = bool(out.get("numerator") and out.get("denominator") and out.get("scale"))
    ms = [{"column": out["value"], "kind": "rate" if rate else "value"}]
    if out.get("numerator") and out["numerator"] != out["value"]:
        ms.append({"column": out["numerator"], "kind": "count"})
    return ms


def measures(card: dict, unit: str | None = None) -> list[dict]:
    """地図・グラフで切り替える値の種類（列・種類・ボタンの名前・単位・桁数、比なら分子・分母・scale）。先頭が初期表示。
    unit を渡すと、その単位に出す値の種類だけ（measures の units に書いた単位に限る値の種類があるため）。"""
    out = card["output"]
    labels = {c["name"]: c for c in [*out["columns"], *(x for cs in (out.get("unit_columns") or {}).values() for x in cs)]}
    per_person = str((card.get("denominator") or {}).get("dataset", "")).startswith("population_")
    res = []
    for m in out.get("measures") or _default_measures(out):
        if unit is not None and m.get("units") and unit not in m["units"]:
            continue
        col = labels.get(m["column"], {"label": m["column"]})
        word = ("人口あたり" if per_person else "割合") if m["kind"] == "rate" else KIND_LABELS[m["kind"]]
        item = {
            "column": m["column"],
            "kind": m["kind"],
            "label": m.get("label") or word,
            "column_label": col["label"],
            "unit": out.get("unit") if m["column"] == out["value"] else col.get("unit"),
            "digits": int(out.get("digits", 1)) if m["kind"] != "count" else 0,
        }
        if m.get("group"):  # 値の種類が多いときの、選択欄の見出し（サイトは同じ group の値を並べて見せる）
            item["group"] = m["group"]
        if m["kind"] in RATIO_KINDS:
            num, den, scale = _ratio_parts(m, out)
            item |= {"numerator": num, "denominator": den, "scale": scale}
            if m.get("funnel") is False:  # 偶然の増減の範囲に意味がない値（推計人口の比など）。ファネルプロットを作らない
                item["funnel"] = False
        # 値の種類ごとの説明（サイトで値を切り替えたときに、カードの計算式・分母・なぜこの分母か・読み方の代わりに出す）
        for key in ("note", "formula", "denominator_description", "denominator_datasets", "denominator_as_of",
                    "why_this_denominator", "interpretation"):
            if m.get(key):
                item[key] = " ".join(m[key].split()) if isinstance(m[key], str) else list(m[key])
        res.append(item)
    return res


def _inputs(card: dict) -> list[dict]:
    out = []
    ids = [card[p]["dataset"] for p in ("numerator", "denominator")] + list(card.get("datasets") or [])
    for ds_id in dict.fromkeys(ids):
        d = specs.load_dataset(ds_id)
        m = manifest.load(ds_id)
        out.append({
            "dataset": ds_id,
            "title": d["title"],
            "publisher": d["publisher"],
            "source_page": d["source_page"],
            "attribution": d["license"]["attribution"],
            "manual_download": any(f.get("manual_download") for f in d.get("files", [])),
            "files": [
                {k: f.get(k) for k in ("url", "as_of", "sha256", "fetched_at", "obtained")} | {"key": key}
                for key, f in (m.get("files") or {}).items()
            ],
        })
    return out


AREA_LABELS = {
    "municipality": ("市区町村コード", "市区町村名"),
    "designated_city_ward": ("政令市の区のコード", "区名"),
    "secondary_medical_area": ("二次医療圏コード", "二次医療圏名"),
    "koso_kuiki": ("構想区域コード", "構想区域名"),
    "prefecture": ("都道府県コード", "都道府県名"),
    "facility": ("医療機関の番号", "医療機関名"),
    "ward_unit": ("病棟の番号", "病棟名"),
}


def _measure_cols(m: dict, out: dict) -> set:
    cols = {m["column"]}
    if m["kind"] in RATIO_KINDS:
        cols |= {m.get(k) or out.get(k) for k in ("numerator", "denominator")}
    return cols - {None}


def unit_skip(card: dict, unit: str) -> set:
    """その単位に出さない値の種類（measures の units で外したもの）の列と、その比の分子・分母。
    その単位に出す値の種類が使う列と、地域の列は除く。表と CSV から外す。"""
    out = card["output"]
    skip, keep = set(), {out.get("area_code"), out.get("area_name")}
    for m in out.get("measures") or []:
        (skip if m.get("units") and unit not in m["units"] else keep).update(_measure_cols(m, out))
    return skip - keep


def view_columns(card: dict, unit: str) -> list[dict]:
    """その単位の結果の列（見出しつき）。output.units のあるカードは、地域の列の見出しを単位に合わせ、
    output.unit_columns の列を地域名のすぐ後ろに入れる。その単位に出さない値の種類の列（unit_skip）は外す。"""
    out = card["output"]
    cols = [dict(c) for c in out["columns"]]
    if not specs.multi_unit(card):
        return cols
    skip = unit_skip(card, unit)
    cols = [c for c in cols if c["name"] not in skip]
    code_label, name_label = AREA_LABELS[unit]
    for c in cols:
        if c["name"] == out["area_code"]:
            c["label"] = code_label
        elif c["name"] == out["area_name"]:
            c["label"] = name_label
    extra = [dict(c) for c in (out.get("unit_columns") or {}).get(unit, [])]
    at = max(i for i, c in enumerate(cols) if c["name"] in (out["area_code"], out["area_name"])) + 1
    return cols[:at] + extra + cols[at:]


def csv_name(card_id: str, unit: str, first: bool) -> str:
    return f"{card_id}.csv" if first else f"{card_id}.{unit}.csv"


def _view(card: dict, unit: str, sample: bool, first: bool) -> tuple[dict, pd.DataFrame]:
    """1つの集計単位の結果（表・要約・都道府県計）と、CSVに書く表。"""
    opts = {"unit": unit} if specs.multi_unit(card) else {}
    df, notes, options = runner.execute(card["id"], sample=sample, **opts)
    types = demand.area_types(unit, sample) if specs.multi_unit(card) and unit in demand.TYPE_UNITS else None
    return make_view(card, unit, df, notes, options, first, types)


def _type_groups(df: pd.DataFrame, out: dict, ms: list[dict], types: pd.DataFrame) -> dict:
    """地域類型（比べる相手）：地域ごとの類型と、類型ごとの要約・計（値の種類ごと）。"""
    of = dict(zip(types["area_code"], types["type"], strict=True))
    t = df[out["area_code"]].map(of)
    stats = {}
    for m in ms:
        prec = m["digits"] + 2
        groups = dict(list(df.groupby(t, sort=False)))
        stats[m["column"]] = {k: _summary(groups[k][m["column"]], prec) | _pooled(groups[k], out, prec, m)
                              for k in demand.AREA_TYPES if k in groups}
    basis = types.set_index("area_code")
    return {"area_type": {
        "labels": dict(demand.AREA_TYPES),
        "rule": demand.TYPE_RULE,
        "basis": "人口は住民基本台帳（令和8年1月1日）の総数、人口密度は総面積（統計でみる市区町村のすがた 2026、2024年）による",
        "of": {c: of.get(c) for c in df[out["area_code"]]},
        "population": {c: _cell(basis["pop_total"].get(c)) for c in df[out["area_code"]]},
        "density": {c: _round(basis["density"].get(c), 1) for c in df[out["area_code"]]},
        "stats": stats,
    }}


def make_view(
    card: dict, unit: str, df: pd.DataFrame, notes: list[str], options: dict, first: bool,
    types: pd.DataFrame | None = None,
) -> tuple[dict, pd.DataFrame]:
    """計算スクリプトの出力（df）から、1つの集計単位の結果を作る。"""
    card_id, out = card["id"], card["output"]
    cols = view_columns(card, unit)
    names = [c["name"] for c in cols]
    where = f"{card_id}（{boundaries.UNIT_NAMES.get(unit, unit)}）"
    # この単位に出さない値の種類の列（unit_skip。医療機関の単位の人口・人口あたりの値など）は、表と CSV に入れない。
    # 計算スクリプトはこの列を返さないか空で返す（値があれば、黙って捨てずに止める）
    skip = unit_skip(card, unit) if specs.multi_unit(card) else set()
    if missing := [c for c in names if c not in df.columns]:
        raise ValueError(f"{where}: output.columns の列 {missing} が計算結果にありません")
    if extra := [c for c in df.columns if c not in names and c not in skip]:
        raise ValueError(f"{where}: 計算結果の列 {extra} を指標カードの output.columns（または unit_columns）に書いてください")
    if filled := [c for c in df.columns if c in skip and df[c].notna().any()]:
        raise ValueError(f"{where}: この単位に出さない値の種類の列 {filled} に値があります（空で返してください）")
    for key in ("area_code", "area_name", "value", "numerator", "denominator"):
        if out.get(key) and out[key] not in names and out[key] not in skip:
            raise ValueError(f"{where}: output.{key}（{out[key]}）が output.columns にありません")
    df = df[names].reset_index(drop=True)
    full, times, time_col = df, None, out.get("time")
    if time_col:
        # 推移を持つ指標：表・地図・要約は最新の時点の行で作り、時点ごとの値は series に入れる
        if time_col not in names:
            raise ValueError(f"{where}: output.time（{time_col}）が output.columns にありません")
        times = sorted(full[time_col].dropna().astype(str).unique())
        df = full[full[time_col].astype(str) == times[-1]].reset_index(drop=True)
    area = df[out["area_code"]]
    if not all(isinstance(v, str) for v in area):
        raise ValueError(f"{where}: 地域コードの列 {out['area_code']} は文字列にしてください（先頭の0を保つため）")
    if bad := sorted({v for v in area if v[:2] not in codes.PREFECTURES}):
        raise ValueError(f"{where}: 先頭2桁が都道府県コードでない地域コードがあります: {bad[:5]}")
    if dup := sorted(area[area.duplicated()].unique()):
        raise ValueError(f"{where}: 地域コードが重複しています: {dup[:5]}")

    ms = measures(card, unit)
    pref = area.str[:2]
    stats = {}
    for m in ms:
        prec = m["digits"] + 2  # 要約は表示より2桁多く持つ
        by_pref = {
            code: {"name": codes.PREFECTURES[code]} | _summary(g[m["column"]], prec) | _pooled(g, out, prec, m)
            for code, g in df.groupby(pref, sort=True)
        }
        stats[m["column"]] = {"summary": _summary(df[m["column"]], prec), "national": _pooled(df, out, prec, m),
                              "by_pref": by_pref}

    view = {
        "unit": unit,
        "options": options,
        "columns": [
            {"name": c["name"], "label": c["label"], "unit": c.get("unit"), "type": _col_type(df[c["name"]])}
            | ({"na_label": c["na_label"]} if c.get("na_label") else {})
            for c in cols
        ],
        "measures": ms,
        "stats": stats,
        "notes": notes,
        "csv": f"results/{csv_name(card_id, unit, first)}",
        "rows": [[_cell(v) for v in row] for row in df.itertuples(index=False, name=None)],
    }
    if types is not None:
        view["groups"] = _type_groups(df, out, ms, types)
    if unit != "facility":
        # 比べる相手との差・比と、ファネルプロットの範囲（chiiki_od.compare）。医療機関の単位は作らない
        of = dict(zip(types["area_code"], types["type"], strict=True)) if types is not None else None
        parts = compare.view_parts(df, ms, out["area_code"], unit, of)
        if parts:
            view["compare"] = parts
    if time_col:
        view["series"] = _series(full, out, int(out.get("digits", 1)) + 2, times, time_col)
        # output.value のほかの値の種類（実数・内訳・割合など）の推移。サイトは、選んだ値の種類の推移を描く
        more = {m["column"]: _series(full, out, m["digits"] + 2, times, time_col, m) for m in ms if m["column"] != out["value"]}
        if more:
            view["measure_series"] = more
    return view, full


def build(card_id: str, sample: bool = False) -> tuple[dict, dict[str, pd.DataFrame]]:
    """指標を集計単位ごとに計算し、サイト用の結果（辞書）と、単位ごとのCSVに書く表を返す。"""
    card = specs.load_card(card_id)
    out = card.get("output")
    if not out:
        raise ValueError(f"{card_id}: 指標カードに output がないため、結果を書き出せません（docs/indicator_card_guide.md）")
    units = specs.units(card)
    views, tables = {}, {}
    for i, unit in enumerate(units):
        views[unit], tables[unit] = _view(card, unit, sample, first=(i == 0))
    doc = {
        "format": FORMAT,
        "indicator": card_id,
        "name": card["name"],
        "card_version": card["version"],
        "script": card["script"],
        "script_sha256": script_hash(card),
        "generated_at": manifest.now(),
        "sample": sample,
        "output": {k: v for k, v in out.items() if k not in ("columns", "unit_columns", "measures")} | {"units": units},
        "units": units,
        "inputs": "tests/fixtures の合成サンプル" if sample else _inputs(card),
        "views": views,
    }
    return doc, tables


def _series(full: pd.DataFrame, out: dict, digits: int, times: list[str], time_col: str, measure: dict | None = None) -> dict:
    """時点ごとの全国・都道府県の値と、地域ごとの値の並び。

    全国・都道府県の値は output.time_stat（pooled＝計、median＝中央値、mean＝平均）。
    指定がなければ、分子・分母があれば計、なければ中央値。
    measure を渡すと、その値の種類の推移（計は、比なら値の種類の分子・分母の合計の比、実数なら合計）。
    """
    t = full[time_col].astype(str)
    kind = out.get("time_stat") or ("pooled" if _pooled(full.head(1), out, digits) else "median")
    if measure is not None:
        num, den, _ = _ratio_parts(measure, out) if measure["kind"] in RATIO_KINDS else (None, None, None)
        out = out | {"value": measure["column"], "numerator": num, "denominator": den}

    def level(g: pd.DataFrame):
        if g.empty:
            return None
        if kind == "pooled":
            return _pooled(g, out, digits, measure).get("pooled")
        if kind == "mean":
            v = g[out["value"]].dropna().astype(float)
            return _round(v.mean(), digits) if len(v) else None
        return _summary(g[out["value"]], digits).get("median")

    pref = full[out["area_code"]].str[:2]
    by_pref = {code: [level(full[(pref == code) & (t == x)]) for x in times] for code in sorted(pref.unique())}
    piv = full.assign(_t=t).groupby([out["area_code"], "_t"], sort=True)[out["value"]].first().unstack("_t")
    piv = piv.reindex(columns=times)  # 値のない地域も null の並びで残す
    res = {
        "time_column": time_col,
        "times": times,
        "kind": kind,
        "national": [level(full[t == x]) for x in times],
        "by_pref": by_pref,
        "areas": {code: [_cell(v) for v in row] for code, row in zip(piv.index, piv.to_numpy(dtype=object), strict=True)},
    }
    if kind == "pooled" and out.get("numerator") and out.get("denominator"):
        res["index"] = _index_series(full, out, times, t, pref)
    return res


def _index_series(full: pd.DataFrame, out: dict, times: list[str], t: pd.Series, pref: pd.Series) -> dict:
    """分子・分母・率の推移を、最初の時点＝100の指数にする（推移の3本線）。

    全国・都道府県は値のある行の分子と分母の合計、地域はその行の分子と分母。率の指数は（分子 ÷ 分母）の比で、
    分子の指数 ÷ 分母の指数 × 100 と同じ。最初の時点の値がない・0のときは指数を出さない。
    """
    num, den, value = out["numerator"], out["denominator"], out["value"]
    ok = full[value].notna() & full[num].notna() & full[den].notna()

    def sums(mask: pd.Series) -> tuple[list, list]:
        g = full[mask & ok].groupby(t[mask & ok])
        n, d = g[num].sum(), g[den].sum()
        return [None if x not in n.index else float(n[x]) for x in times], [None if x not in d.index else float(d[x]) for x in times]

    def idx(vals: list) -> list:
        b = vals[0]
        return [None if b in (None, 0) or v is None else round(v / b * 100, 1) for v in vals]

    def block(ns: list, ds: list) -> dict:
        rate = [None if n is None or not d else n / d for n, d in zip(ns, ds, strict=True)]
        whole = lambda xs: [None if x is None else int(x) if float(x).is_integer() else round(x, 4) for x in xs]  # noqa: E731
        return {"numerator": whole(ns), "denominator": whole(ds),
                "numerator_index": idx(ns), "denominator_index": idx(ds), "rate_index": idx(rate)}

    every = pd.Series(True, index=full.index)
    code = full[out["area_code"]]
    areas = {c: block(*sums(code == c)) for c in sorted(code.unique())}
    return {
        "base": times[0],
        "national": block(*sums(every)),
        "by_pref": {code: block(*sums(pref == code)) for code in sorted(pref.unique())},
        "areas": areas,
    }


def _dump(doc: dict) -> str:
    """行は1行ずつ書く（作り直したときの差分を読みやすくする）。比べる相手・ファネルの並びは値の種類ごとに、推移は単位ごとに1行で書く。"""
    head = json.loads(json.dumps(doc))
    compact = {}
    for unit, v in head["views"].items():
        v["rows"] = f"__ROWS_{unit}__"
        for col, part in (v.get("compare") or {}).items():
            key = f"__CMP_{unit}_{col}__"
            compact[key] = part
            v["compare"][col] = key
        if v.get("series"):  # 推移（地域ごとの並び・指数）も詰めて書く
            key = f"__SER_{unit}__"
            compact[key] = v["series"]
            v["series"] = key
        for col, part in (v.get("measure_series") or {}).items():
            key = f"__MSER_{unit}_{col}__"
            compact[key] = part
            v["measure_series"][col] = key
    text = json.dumps(head, ensure_ascii=False, indent=1)
    for unit, v in doc["views"].items():
        rows = ",\n".join(json.dumps(r, ensure_ascii=False) for r in v["rows"])
        text = text.replace(f'"__ROWS_{unit}__"', "[\n" + rows + "\n]")
    for key, part in compact.items():
        text = text.replace(f'"{key}"', json.dumps(part, ensure_ascii=False, separators=(",", ":")))
    return text + "\n"


def export(card_id: str, sample: bool = False, out_dir: Path | None = None) -> Path:
    if sample and out_dir is None:
        raise ValueError("合成サンプルの結果は site/results に書けません。--out で別のフォルダを指定してください")
    out_dir = Path(out_dir) if out_dir else results_dir()
    doc, tables = build(card_id, sample=sample)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{card_id}.json").write_text(_dump(doc), encoding="utf-8")
    for unit, df in tables.items():
        name = doc["views"][unit]["csv"].split("/")[-1]
        df.to_csv(out_dir / name, index=False, encoding="utf-8-sig", lineterminator="\n")
    # 単位を減らしたときに残る古いCSVを消す
    keep = {doc["views"][u]["csv"].split("/")[-1] for u in tables}
    for p in out_dir.glob(f"{card_id}.*.csv"):
        if p.name not in keep and p.name.split(".")[1] in boundaries.UNIT_NAMES:
            p.unlink()
    return out_dir / f"{card_id}.json"


def rederive(card_id: str, out_dir: Path | None = None) -> Path:
    """いまの結果のファイルの行から、要約・比べる相手・ファネルなどを作り直す（計算スクリプトは動かさない）。

    推移のある結果（views[単位].series がある）は、ファネルを出すかどうかの規則を当て直すだけで、ほかは変えない。
    カードの版だけが結果と違うとき（説明や output.measures だけを変えたとき）は、作り直して結果の版をカードに合わせる。

    元データが手元にない指標で、計算の方法を変えずに results.py の要約だけを足し直すときに使う。
    行・注記・計算の条件・入力のハッシュ・生成日時は元の結果のまま。指標カードと計算スクリプトが結果と食い違っていれば作らない。
    """
    out_dir = Path(out_dir) if out_dir else results_dir()
    path = out_dir / f"{card_id}.json"
    old = json.loads(path.read_text(encoding="utf-8"))
    card = specs.load_card(card_id)
    # カードの版だけが違うとき（説明や、値の種類 output.measures だけを変えたとき）は、行から作り直してよい。
    # 計算スクリプト・集計単位・列が結果と同じなら、行は同じ計算の結果なので。それ以外の食い違いは、計算し直す
    problems = [p for p in status(card, old) if not p.startswith("chiiki-od results ")]
    version_only = bool(problems) and all(p.startswith("指標カードは v") for p in problems)
    if problems and not version_only:
        raise ValueError(f"{card_id}: 結果がカード・スクリプトと食い違っているので、行から作り直せません（{problems[0]}）")
    views = {}
    for i, unit in enumerate(old["units"]):
        v = old["views"][unit]
        if v.get("series") and version_only:
            raise ValueError(f"{card_id}: 推移のある結果は、カードを変えたあとに行から作り直せません（chiiki-od results で作る）")
        if v.get("series"):
            # 推移のある結果は、行だけからは要約と推移を作り直せない。ファネルを出すかどうかの規則（φ が大きすぎれば出さない）だけは、
            # 結果にある φ から決まるので、いまのファネルに当て直す。ほかは元のまま
            cmp = {col: {**part, "funnel": compare.hide_if_overdispersed(part["funnel"]) if part.get("funnel") else part.get("funnel")}
                   for col, part in (v.get("compare") or {}).items()}
            views[unit] = v | ({"compare": cmp} if "compare" in v else {})
            continue
        names = [c["name"] for c in view_columns(card, unit)]
        data = {}
        for j, name in enumerate(names):
            vals = [r[j] for r in v["rows"]]
            known = [x for x in vals if x is not None]
            if known and all(isinstance(x, int) and not isinstance(x, bool) for x in known):
                data[name] = pd.array(vals, dtype="Int64")
            elif known and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in known):
                data[name] = pd.array(vals, dtype="Float64")
            else:
                data[name] = pd.Series(vals, dtype="object")
        df = pd.DataFrame(data)
        types = demand.area_types(unit) if specs.multi_unit(card) and unit in demand.TYPE_UNITS else None
        views[unit], _ = make_view(card, unit, df, v["notes"], v["options"], first=(i == 0), types=types)
        if [r for r in views[unit]["rows"]] != v["rows"]:
            raise ValueError(f"{card_id}（{unit}）: 作り直した行が元の行と一致しません")
    doc = old | {"views": views}
    if version_only:  # カードから来る項目を、いまのカードに合わせる（行・注記・入力・生成日時は元のまま）
        out = card["output"]
        doc |= {"name": card["name"], "card_version": card["version"],
                "output": {k: v for k, v in out.items() if k not in ("columns", "unit_columns", "measures")} | {"units": old["units"]}}
    path.write_text(_dump(doc), encoding="utf-8")
    return path


def exportable() -> list[str]:
    """chiiki-od results を引数なしで実行したときに作る指標。サイトに出さない指標は除く。"""
    cards = [specs.load_card(p.stem) for p in specs.card_files()]
    return [c["id"] for c in cards if c.get("output") and specs.on_site(c)]


def status(card: dict, doc: dict) -> list[str]:
    """結果がカード・スクリプトと食い違っている点（古い結果）を返す。"""
    cid = card["id"]
    out = []
    if doc.get("format") != FORMAT:
        out.append(f"結果の形式が古い版（format {doc.get('format')}）です")
    if doc.get("card_version") != card.get("version"):
        out.append(f"指標カードは v{card.get('version')}、結果は v{doc.get('card_version')} で作られています")
    if doc.get("script_sha256") != script_hash(card):
        out.append("計算スクリプトが、結果を作った後に変わっています")
    if card.get("output") and doc.get("format") == FORMAT:
        if doc.get("units") != specs.units(card):
            out.append("結果の集計単位が指標カードの output.units と一致しません")
        for unit, v in (doc.get("views") or {}).items():
            if unit in specs.units(card) and [c["name"] for c in v.get("columns", [])] != [
                c["name"] for c in view_columns(card, unit)
            ]:
                out.append(f"結果の列（{boundaries.UNIT_NAMES.get(unit, unit)}）が指標カードの output.columns と一致しません")
    if out:
        out.append(f"chiiki-od results {cid} で作り直してください")
    return out


def map_warnings(card: dict, doc: dict, geo: dict[str, set[str]]) -> list[str]:
    """サイトの地図に出ない地域・出ない理由を、集計単位ごとに返す（地図の境界は site/geo/。時点は令和8年1月1日の市区町村）。"""
    res = []
    for unit, v in (doc.get("views") or {}).items():
        word = boundaries.UNIT_NAMES.get(unit, unit)
        try:
            ix = [c["name"] for c in v["columns"]].index(doc["output"]["area_code"])
        except (KeyError, ValueError):
            continue
        cov = boundaries.map_coverage(unit, [r[ix] for r in v.get("rows", [])], geo)
        if not cov["shown"]:
            if unit != "facility":  # 医療機関の単位は、もともと地図を出さない
                res.append(f"{word}：地図は出ません（{cov['reason']}）")
        elif cov["missing"]:
            eg = "、".join(cov["missing"][:5])
            res.append(f"{word}：地図の境界にない地域コードが{len(cov['missing'])}件あり、地図では値なしになります（例：{eg}）。"
                       "境界は令和8年1月1日の市区町村・令和7年度の構想区域です")
    return res


def check(out_dir: Path | None = None) -> specs.CheckResult:
    """site/results/ の結果を検証する（CIで毎回実行）。"""
    res = specs.CheckResult()
    d = Path(out_dir) if out_dir else results_dir()
    cards = {p.stem: specs.load_card(p.stem) for p in specs.card_files()}
    geo = boundaries.layer_codes()
    found = set()
    for p in sorted(d.glob("*.json")) if d.exists() else []:
        where = f"site/results/{p.name}"
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            res.errors.append(f"{where}: JSONとして読めません（{e}）")
            continue
        cid = doc.get("indicator")
        found.add(cid)
        if cid != p.stem:
            res.errors.append(f"{where}: indicator（{cid}）がファイル名と一致しません")
        if cid not in cards:
            res.errors.append(f"{where}: 指標カード indicators/{cid}.yaml がありません")
            continue
        if not specs.on_site(cards[cid]):
            res.errors.append(
                f"{where}: サイトに出さない指標（hidden_from_site）の結果です。site/results に置くと公開されるので消してください"
            )
            continue
        if doc.get("sample"):
            res.errors.append(f"{where}: 合成サンプルの結果です。公開する結果は実データで作ってください")
        if doc.get("format") != FORMAT:
            # サイトは format 2（集計単位ごとの views）しか読めない
            res.errors.append(f"{where}: 結果の形式が古い版（format {doc.get('format')}）です。chiiki-od results {cid} で作り直してください")
            continue
        for unit, v in (doc.get("views") or {}).items():
            csv_file = str(v.get("csv", "")).split("/")[-1]
            if not csv_file or not (d / csv_file).exists():
                res.errors.append(f"{where}: 対になる {csv_file or cid + '.csv'}（{unit}）がありません")
            if len({len(r) for r in v.get("rows", [])} | {len(v.get("columns", []))}) > 1:
                res.errors.append(f"{where}: {unit} の行の長さが列の数と一致しません")
        if not doc.get("views"):
            res.errors.append(f"{where}: views がありません")
        res.warnings += [f"{where}: {m}" for m in status(cards[cid], doc)]
        if geo:
            res.warnings += [f"{where}: {m}" for m in map_warnings(cards[cid], doc, geo)]
    for cid, c in cards.items():
        if not specs.on_site(c):
            continue
        if not c.get("output"):
            res.warnings.append(f"indicators/{cid}.yaml: output がないため、サイトで結果を出せません")
        elif cid not in found:
            res.warnings.append(f"indicators/{cid}.yaml: 結果が site/results にありません（chiiki-od results {cid}）")
    return res
