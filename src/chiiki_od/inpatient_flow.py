"""構想区域の入院患者の流出率・流入率（厚生労働省「2040年に向けた地域医療構想」の見える化、令和7年度）。

2つのデータセットを読む。

- inpatient_flow_r7：④「構想区域の流出率及び流入率」（NDB、2024年度）。
  シート「流出率」「流入率」に、構想区域ごとの帳票が339個縦に並ぶ。各帳票は「(1)構想区域の状況」（病床数など）、
  「(2)流出率」（または流入率）の「全体の流出率」の値、その下に機能区分（高度急性期+急性期・包括期・慢性期）ごとの
  相手の構想区域と構成比の表が横に3つ並ぶ。相手の表は一定数以上の患者がいる区域だけで、少ない行は載っていない。
  流出率のシートの表は「自構想区域に居住する者が入院した構想区域の構成比」、流入率のシートの表は
  「自構想区域の医療機関に入院した者が居住する構想区域の構成比」。どちらも自区域の行を含む。
- koso_detail_r7：③「構想区域の医療機関の病床数・診療実績等」の各シートの「⑨推計流出患者割合」「⑨推計流入患者割合」
  （患者調査、2023年）。「▲3.5%」「+8.5%」のような文字で、「XXX」（三重県）と「-」は値なし。

主な表は構想区域ごとの1行（全体の率）。相手の区域ごとの構成比は付属の表 pairs に残す。
"""

from __future__ import annotations

import re

import pandas as pd

from . import areas, paths

FLOW = "inpatient_flow_r7"
DETAIL = "koso_detail_r7"
FLOW_SAMPLE = "inpatient_flow_sample.csv"
PAIRS_SAMPLE = "inpatient_flow_pairs_sample.csv"
DETAIL_SAMPLE = "koso_detail_sample.csv"

FUNCTIONS = {"高度急性期+急性期": "acute", "包括期": "houkatsu", "慢性期": "chronic"}
FUNCTION_LABELS = {"acute": "高度急性期＋急性期", "houkatsu": "包括期", "chronic": "慢性期"}
DIRECTIONS = {"流出率": "outflow", "流入率": "inflow"}
OVERALL_LABELS = {"outflow": "全体の流出率", "inflow": "全体の流入率"}
TITLE = "流入率・流出率"


def _code4(v) -> str:
    return str(int(v)).zfill(4)


# ---- ④ 流出率・流入率（NDB） ------------------------------------------------------

def parse_flow_sheet(rows: list[list], direction: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """1つのシート（流出率または流入率）の帳票を読み、全体の率（構想区域ごと）と相手の区域ごとの構成比を返す。"""
    overall, pairs = [], []
    i, n, cur = 0, len(rows), None
    while i < n:
        r = rows[i]
        head = r[0] if r else None
        if head == "(1)構想区域の状況":
            d, c = rows[i + 4], rows[i + 5]
            cur = {"koso_kuiki_code": _code4(c[0]), "pref_name": d[1], "koso_kuiki_name": d[2]}
            i += 1
            continue
        if isinstance(head, str) and head.startswith("(2)"):
            if cur is None:
                raise ValueError(f"{i + 1}行目：構想区域の状況より前に {head} があります")
            label, value = rows[i + 1][1], rows[i + 1][3]
            if label != OVERALL_LABELS[direction]:
                raise ValueError(f"{cur['koso_kuiki_code']}：「{OVERALL_LABELS[direction]}」がありません（{label!r}）")
            overall.append({**cur, f"{direction}_total": float(value)})
            hdr = rows[i + 4]
            groups = [(j, hdr[j]) for j in range(len(hdr)) if hdr[j]]
            unknown = [g for _, g in groups if g not in FUNCTIONS]
            if unknown:
                raise ValueError(f"{cur['koso_kuiki_code']}：知らない機能区分 {unknown}")
            rank = {g: 0 for _, g in groups}
            k = i + 6
            while k < n and not (rows[k] and rows[k][0] == TITLE):
                rr = rows[k]
                for j, g in groups:
                    if j + 5 < len(rr) and rr[j + 2] is not None:
                        rank[g] += 1
                        pairs.append({
                            "direction": direction, "koso_kuiki_code": cur["koso_kuiki_code"],
                            "function": FUNCTIONS[g], "rank": rank[g],
                            "other_pref_code": str(int(rr[j])).zfill(2), "other_koso_kuiki_code": _code4(rr[j + 2]),
                            "other_koso_kuiki_name": rr[j + 3], "share": float(rr[j + 5]),
                        })
                k += 1
            cur = None
            i = k
            continue
        i += 1
    return pd.DataFrame(overall), pd.DataFrame(pairs)


def _sheet_rows(path, sheet: str) -> list[list]:
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        return [list(r) for r in wb[sheet].iter_rows(values_only=True)]
    finally:
        wb.close()


def check_flow(main: pd.DataFrame, pairs: pd.DataFrame, ref_codes: set[str]) -> dict:
    """構想区域のコード・率の範囲・自区域の行の有無を確かめる。"""
    codes = set(main["koso_kuiki_code"])
    others = set(pairs["other_koso_kuiki_code"])
    self_rows = pairs[pairs["koso_kuiki_code"] == pairs["other_koso_kuiki_code"]]
    have = self_rows.groupby(["direction", "function"])["koso_kuiki_code"].nunique()
    lists = pairs.groupby(["direction", "function"])["koso_kuiki_code"].nunique()
    shown = pairs.groupby(["direction", "koso_kuiki_code", "function"])["share"].sum()
    return {
        "areas": len(main),
        "not_in_reference": sorted(codes - ref_codes),
        "reference_missing": sorted(ref_codes - codes),
        "others_not_in_reference": sorted(others - ref_codes),
        "rates_out_of_range": int(((main[["outflow_total", "inflow_total"]] < 0) | (main[["outflow_total", "inflow_total"]] > 1)).sum().sum()),
        "shares_out_of_range": int(((pairs["share"] <= 0) | (pairs["share"] > 1)).sum()),
        "pairs": {f"{d}.{f}": int(v) for (d, f), v in pairs.groupby(["direction", "function"]).size().items()},
        "areas_with_list": {f"{d}.{f}": int(v) for (d, f), v in lists.items()},
        "areas_with_self_row": {f"{d}.{f}": int(v) for (d, f), v in have.items()},
        "shown_share_median": {d: round(float(shown.loc[d].median()), 4) for d in DIRECTIONS.values()},
    }


def parse_flow_dataset(ds: dict):
    from .fetch import raw_path

    path = raw_path(ds["id"], ds["files"][0])
    parts = {}
    for sheet, direction in DIRECTIONS.items():
        parts[direction] = parse_flow_sheet(_sheet_rows(path, sheet), direction)
    out, inn = parts["outflow"][0], parts["inflow"][0]
    key = ["koso_kuiki_code", "pref_name", "koso_kuiki_name"]
    if out[key].values.tolist() != inn[key].values.tolist():
        raise ValueError("流出率と流入率のシートで構想区域の並びが違います")
    main = out.merge(inn[["koso_kuiki_code", "inflow_total"]], on="koso_kuiki_code", validate="one_to_one")
    main.insert(1, "pref_code", main["koso_kuiki_code"].str[:2])
    pairs = pd.concat([parts["outflow"][1], parts["inflow"][1]], ignore_index=True)
    ref_codes = set(areas.koso_reference()["koso_kuiki_code"].dropna())
    report = check_flow(main, pairs, ref_codes)
    print(f"  構想区域 {report['areas']}、相手の区域ごとの行 {len(pairs):,}。見えている構成比の合計の中央値 {report['shown_share_median']}")
    if report["not_in_reference"] or report["reference_missing"] or report["others_not_in_reference"]:
        print(f"  注意: 対応表と合わないコード {report['not_in_reference']} / {report['reference_missing']} / {report['others_not_in_reference']}")
    if report["rates_out_of_range"] or report["shares_out_of_range"]:
        print(f"  注意: 0〜1 の外の値（全体の率 {report['rates_out_of_range']}、構成比 {report['shares_out_of_range']}）")
    return main, report, {"pairs": pairs}


# ---- ③ 患者調査の推計流出・流入患者割合 --------------------------------------------

DETAIL_ITEMS = {"⑨推計流出患者割合": "est_outflow", "⑨推計流入患者割合": "est_inflow"}
_PCT = re.compile(r"^([▲+＋−-]?)(\d+(?:\.\d+)?)%$")


def parse_pct_text(text: str) -> float | None:
    """「▲3.5%」→ 3.5、「+8.5%」→ 8.5（割合の大きさ。▲は流出の向きを表す）。「XXX」「-」は None。"""
    s = str(text).strip().replace("％", "%")
    if s in ("XXX", "-", "－", ""):
        return None
    m = _PCT.match(s)
    if not m:
        raise ValueError(f"割合として読めません: {text!r}")
    return float(m.group(2))


def parse_detail_rows(sheet_name: str, rows: list[list]) -> dict:
    """③の1シート（1構想区域）から、構想区域と⑨の2つの割合を読む。"""
    data, code_row = rows[6], rows[7]
    rec = {"koso_kuiki_code": _code4(code_row[0]), "pref_name": data[1], "koso_kuiki_name": data[2], "sheet": sheet_name}
    found = {}
    for v in code_row:
        if isinstance(v, str) and "：" in v:
            label, value = v.split("：", 1)
            if label in DETAIL_ITEMS:
                found[DETAIL_ITEMS[label]] = value.strip()
    for item in DETAIL_ITEMS.values():
        if item not in found:
            raise ValueError(f"{sheet_name}：{item} の欄がありません")
        rec[f"{item}_text"] = found[item]
        rec[f"{item}_pct"] = parse_pct_text(found[item])
    return rec


def parse_detail_dataset(ds: dict):
    import openpyxl

    from .fetch import raw_path

    path = raw_path(ds["id"], ds["files"][0])
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        recs = [parse_detail_rows(ws.title, [list(r) for r in ws.iter_rows(min_row=1, max_row=8, values_only=True)])
                for ws in wb.worksheets]
    finally:
        wb.close()
    df = pd.DataFrame(recs)
    df.insert(1, "pref_code", df["koso_kuiki_code"].str[:2])
    ref_codes = set(areas.koso_reference()["koso_kuiki_code"].dropna())
    signs = {item: df[f"{item}_text"].str[:1].value_counts().to_dict() for item in DETAIL_ITEMS.values()}
    report = {
        "areas": len(df),
        "not_in_reference": sorted(set(df["koso_kuiki_code"]) - ref_codes),
        "missing": {item: df.loc[df[f"{item}_pct"].isna(), f"{item}_text"].value_counts().to_dict() for item in DETAIL_ITEMS.values()},
        "first_char": signs,
    }
    print(f"  構想区域 {len(df)}。値なし {report['missing']}")
    return df, report


# ---- 指標で使う処理 ---------------------------------------------------------------

def _read_sample(name: str) -> pd.DataFrame:
    return pd.read_csv(paths.FIXTURES / name, dtype=str, encoding="utf-8-sig")


def load_flow(sample: bool = False) -> pd.DataFrame:
    if sample:
        df = _read_sample(FLOW_SAMPLE)
        for c in ("outflow_total", "inflow_total"):
            df[c] = pd.to_numeric(df[c])
        return df
    return pd.read_parquet(paths.PROCESSED / f"{FLOW}.parquet")


def load_pairs(sample: bool = False) -> pd.DataFrame:
    if sample:
        df = _read_sample(PAIRS_SAMPLE)
        df["rank"] = pd.to_numeric(df["rank"]).astype(int)
        df["share"] = pd.to_numeric(df["share"])
        return df
    return pd.read_parquet(paths.PROCESSED / f"{FLOW}__pairs.parquet")


def load_detail(sample: bool = False) -> pd.DataFrame:
    if sample:
        df = _read_sample(DETAIL_SAMPLE)
        for c in ("est_outflow_pct", "est_inflow_pct"):
            df[c] = pd.to_numeric(df[c])
        return df
    return pd.read_parquet(paths.PROCESSED / f"{DETAIL}.parquet")


def _pct(x: pd.Series, digits: int = 1) -> pd.Series:
    return (x * 100).round(digits)


def build(direction: str, flow: pd.DataFrame, pairs: pd.DataFrame, detail: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """構想区域ごとの流出率（direction="outflow"）または流入率（"inflow"）の結果の表。

    - {d}_pct：全体の率（％、元の表の値 × 100）
    - {d}_{f}_pct：機能区分 f の率 = 100 −（自区域の構成比 × 100）。自区域の行が載っていない区域は空欄
    - {d}_{f}_self_pct：自区域の構成比（％）
    - {d}_{f}_top_name・{d}_{f}_top_pct：自区域以外で構成比が最大の相手の区域（ほかの都道府県なら名前に県名を添える）と構成比
    - {d}_{f}_shown_pct：表に載っている構成比の合計（％）。100 に届かない分は、患者が少なく載っていない区域
    - est_{d}_pct：患者調査（2023年）の推計流出（流入）患者割合（％）
    """
    d = direction
    res = flow[["koso_kuiki_code", "koso_kuiki_name", "pref_code", "pref_name", f"{d}_total"]].copy()
    res = res.rename(columns={"koso_kuiki_code": "area_code", "koso_kuiki_name": "area_name"})
    res[f"{d}_pct"] = _pct(res.pop(f"{d}_total"))
    p = pairs[pairs["direction"] == d]
    pref_names = flow.drop_duplicates("pref_code").set_index("pref_code")["pref_name"].to_dict()
    is_self = p["koso_kuiki_code"] == p["other_koso_kuiki_code"]
    for f in FUNCTIONS.values():
        pf = p[p["function"] == f]
        self_share = pf[is_self.loc[pf.index]].set_index("koso_kuiki_code")["share"]
        shown = pf.groupby("koso_kuiki_code")["share"].sum()
        others = pf[~is_self.loc[pf.index]].sort_values(["koso_kuiki_code", "share", "rank"], ascending=[True, False, True])
        top = others.drop_duplicates("koso_kuiki_code").set_index("koso_kuiki_code")
        own_pref = top.index.str[:2]
        top_name = top["other_koso_kuiki_name"].where(
            top["other_pref_code"] == own_pref,
            top["other_koso_kuiki_name"] + "（" + top["other_pref_code"].map(pref_names) + "）",
        )
        code = res["area_code"]
        res[f"{d}_{f}_pct"] = (100 - _pct(code.map(self_share), 4)).round(1)
        res[f"{d}_{f}_self_pct"] = _pct(code.map(self_share))
        res[f"{d}_{f}_top_name"] = code.map(top_name)
        res[f"{d}_{f}_top_pct"] = _pct(code.map(top["share"]))
        res[f"{d}_{f}_shown_pct"] = _pct(code.map(shown))
    res = res.merge(detail[["koso_kuiki_code", f"est_{d}_pct"]].rename(columns={"koso_kuiki_code": "area_code"}),
                    on="area_code", how="left", validate="one_to_one")
    word = {"outflow": "流出", "inflow": "流入"}[d]
    v = res[f"{d}_pct"]
    notes = [
        f"構想区域 {len(res)}。全体の{word}率の中央値 {v.median():.1f}％（最小 {v.min():.1f}％・最大 {v.max():.1f}％）。"
        f"{word}率が20％以上の区域 {int((v >= 20).sum())}",
        "全体の値（全国の値）はない。患者数が公表されていないので、二次医療圏・都道府県にはまとめられない",
    ]
    for f, label in FUNCTION_LABELS.items():
        miss = int(res[f"{d}_{f}_pct"].isna().sum())
        if miss:
            notes.append(f"{label}の{word}率は {miss} 区域で空欄（自区域の行が載っていない、または機能区分の表がない）")
    est = res[f"est_{d}_pct"]
    notes.append(f"患者調査（2023年）の推計{word}患者割合のある区域 {int(est.notna().sum())}（中央値 {est.median():.1f}％）")
    return res, notes
