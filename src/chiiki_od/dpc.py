"""DPC「退院患者調査」の結果報告（厚生労働省）の医療機関別の表。

変換（parse_dataset）と、指標で使う共通の処理を置く。

- 年度：令和6年度から、1年度は6月から翌年5月（令和6年度＝2024年6月〜2025年5月）。令和5年度までは4月〜翌年3月。
- 病院の番号：「告示番号」はその年度の番号、「通番」は前の年度の結果報告の告示番号（その年度から参加した病院は「-」）。
  年度をまたいでつなぐときは、今年度の通番＝前年度の告示番号でつなぐ。
- 合併・分割：施設概要表の別シート「合併分割医療機関の取扱い」。合併の前後で同じ告示番号の行が2つあることがあり、
  吸収された病院は合併の前の月の分だけを出している。提出月数で年換算した値を合算すると、同じ月を二重に数えて膨らむので、
  合併のまとまりは合算だけにして年換算しない（共同研究者の助言、2026-12-11）。
- 年換算：提出月数が12に満たない病院（合併・分割に当たらないもの）は、件数×12÷提出月数。
"""

from __future__ import annotations

import re
import unicodedata

import numpy as np
import pandas as pd

from . import areas, paths

MDC_NAMES = {
    "01": "神経系疾患", "02": "眼科系疾患", "03": "耳鼻咽喉科系疾患", "04": "呼吸器系疾患", "05": "循環器系疾患",
    "06": "消化器系疾患、肝臓・胆道・膵臓疾患", "07": "筋骨格系疾患", "08": "皮膚・皮下組織の疾患", "09": "乳房の疾患",
    "10": "内分泌・栄養・代謝に関する疾患", "11": "腎・尿路系疾患及び男性生殖器系疾患",
    "12": "女性生殖器系疾患及び産褥期疾患・異常妊娠分娩", "13": "血液・造血器・免疫臓器の疾患", "14": "新生児疾患、先天性奇形",
    "15": "小児疾患", "16": "外傷・熱傷・中毒", "17": "精神疾患", "18": "その他",
}
MDC = [f"mdc{k}" for k in MDC_NAMES]
# 「手術・化学療法・放射線療法・全身麻酔について」の表の件数（元の列 → 変換後の列）
CARE = {"手術有": "surgery", "化学療法有": "chemotherapy", "放射線療法有": "radiotherapy", "救急車搬送有": "ambulance",
        "いずれか有": "any_of_four", "全身麻酔": "general_anesthesia"}
COUNT_COLS = ["discharges", *MDC, *CARE.values()]
KEY = ["kokuji", "tsuban"]
MASK_BELOW = 10  # 病院ごとの MDC別件数は、公表の MDC別件数の表（10症例未満は「-」）にそろえて10件未満を出さない

R6, R5 = "dpc_discharge_r6", "dpc_discharge_r5"
SAMPLE = {R6: "dpc_r6_sample.csv", R5: "dpc_r5_sample.csv"}
SAMPLE_MERGERS = {R6: "dpc_r6_mergers_sample.csv", R5: "dpc_r5_mergers_sample.csv"}


# ---- 変換 ----------------------------------------------------------------------

def _rows(path, sheet: str | None = None) -> list[list]:
    import python_calamine as pc

    wb = pc.CalamineWorkbook.from_path(str(path))
    return wb.get_sheet_by_name(sheet or wb.sheet_names[0]).to_python(skip_empty_area=False)


def _code(v) -> str:
    """告示番号・通番・市町村番号（文字列。数値として読まれたときは5桁に戻す）。"""
    if isinstance(v, float) and v.is_integer():
        return f"{int(v):05d}"
    return unicodedata.normalize("NFKC", str(v)).strip()


def _num(v) -> float:
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return np.nan


def _head(v) -> str:
    """見出しの「※1」と改行・空白を除く（「都道\\n府県」→「都道府県」）。"""
    return re.sub(r"※\d+|\s", "", str(v))


def norm_name(s) -> str:
    """病院名を比べるための形（全角・半角、空白、法人の種類の語をそろえる）。"""
    s = unicodedata.normalize("NFKC", str(s))
    return re.sub(r"\s|社会医療法人|医療法人|社団|財団|特定|一般|公益|\(|\)", "", s)


OVERVIEW = {"告示番号": "kokuji", "通番": "tsuban", "市町村番号": "municipality_code", "都道府県": "pref_name",
            "施設名": "facility_name", "病院類型": "hospital_type", "DPC算定病床数": "dpc_beds", "病床総数": "total_beds"}


def parse_overview(path) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """施設概要表（1行1病院。合併の前後は同じ告示番号で2行のことがある）と、合併分割の取扱いの表。"""
    rows = _rows(path, "施設概要表")
    head = [_head(h) for h in rows[0]]
    idx = {new: head.index(old) for old, new in OVERVIEW.items()}
    idx["months"] = next(i for i, h in enumerate(head) if "提出月数" in h)
    recs = []
    for r in rows[1:]:
        if not re.fullmatch(r"\d{5}", _code(r[0])):
            continue  # 注記の行
        rec = {k: _code(r[i]) for k, i in idx.items() if k in ("kokuji", "tsuban", "municipality_code")}
        rec |= {k: str(r[i]).strip() for k, i in idx.items() if k in ("pref_name", "facility_name", "hospital_type")}
        rec |= {k: _num(r[i]) for k, i in idx.items() if k in ("dpc_beds", "total_beds", "months")}
        recs.append(rec)
    ov = pd.DataFrame(recs)
    ov["months"] = ov["months"].round().astype("Int64")
    if ov.duplicated(KEY).any():
        raise ValueError("施設概要表に、告示番号と通番が同じ行が2つあります")
    mg, corrections = parse_mergers(_rows(path, "合併分割医療機関の取扱い"), ov)
    report = {"rows": len(ov), "kokuji_duplicated": int(ov["kokuji"].duplicated().sum()),
              "months": {str(k): int(v) for k, v in ov["months"].value_counts(dropna=False).sort_index().items()},
              "merger_events": int(mg["event"].nunique()) if len(mg) else 0, "merger_tsuban_corrected": corrections}
    return ov, mg, report


def parse_mergers(rows: list[list], ov: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """「合併分割医療機関の取扱い」を1行1病院（合併・分割の前か後か）の表にする。

    表の通番が施設概要表と合わないときは、同じ告示番号で病院名が同じ施設概要表の行の通番に直す（直した内容を返す）。
    """
    recs, event, corrections = [], 0, []
    for r in rows[2:]:
        r = [*r, *[""] * 9][:9]
        if str(r[0]).strip():
            event += 1
            date, kind, note = str(r[0]).strip()[:10], str(r[1]).strip(), str(r[8]).strip()
        if not event:
            continue
        for side, (k, t, name) in (("before", r[2:5]), ("after", r[5:8])):
            if _code(k) and re.fullmatch(r"\d{5}", _code(k)):
                recs.append({"event": event, "date": date, "kind": kind, "side": side, "kokuji": _code(k),
                             "tsuban_in_sheet": _code(t), "facility_name": str(name).strip(), "note": note})
    mg = pd.DataFrame(recs, columns=["event", "date", "kind", "side", "kokuji", "tsuban_in_sheet", "facility_name", "note"])
    known = set(map(tuple, ov[KEY].to_numpy()))
    tsuban = []
    for _, m in mg.iterrows():
        if (m["kokuji"], m["tsuban_in_sheet"]) in known:
            tsuban.append(m["tsuban_in_sheet"])
            continue
        cand = ov[(ov["kokuji"] == m["kokuji"]) & (ov["facility_name"].map(norm_name) == norm_name(m["facility_name"]))]
        if len(cand) != 1:
            raise ValueError(f"合併分割の表の {m['kokuji']}・{m['tsuban_in_sheet']}（{m['facility_name']}）が施設概要表にありません")
        tsuban.append(cand["tsuban"].iloc[0])
        corrections.append(f"{m['facility_name']}：告示番号 {m['kokuji']} の通番 {m['tsuban_in_sheet']} → 施設概要表の {tsuban[-1]}")
    mg.insert(5, "tsuban", tsuban)
    return mg, corrections


def _table(path, header_rows: int) -> tuple[list[str], list[list]]:
    rows = _rows(path)
    body = [r for r in rows[header_rows:] if re.fullmatch(r"\d{5}", _code(r[0]))]
    return rows[:header_rows], body


def parse_counts(files: dict) -> tuple[pd.DataFrame, dict]:
    """令和6年度の医療機関別の4表（分析対象数・施設別MDC比率・手術など・在院日数の件数）を1行1病院にまとめる。"""
    # (1) 分析対象外としたデータの状況：分析対象数（件数のない病院も0で載る）
    head, body = _table(files["exclusions"], 2)
    i = [_head(h) for h in head[0]].index("分析対象数")
    t = pd.DataFrame([[_code(r[0]), _code(r[1]), _num(r[i])] for r in body], columns=[*KEY, "discharges"])
    # (11) 施設別MDC比率：比率×件数（全体）で MDC別の件数にする（件数のない病院は空欄）
    _, body = _table(files["mdc_ratio"], 2)
    m = pd.DataFrame([[_code(r[0]), _code(r[1]), *[_num(v) for v in r[3:23]]] for r in body],
                     columns=[*KEY, *[f"r{k}" for k in MDC_NAMES], "r_all", "n_all"])
    est = m[[f"r{k}" for k in MDC_NAMES]].mul(m["n_all"], axis=0)
    off = float((est - est.round()).abs().max().max()) if len(est) else 0.0
    m[MDC] = est.round().to_numpy()
    # (14) 手術・化学療法・放射線療法・全身麻酔について：件数
    head, body = _table(files["care"], 3)
    sub = [_head(h) for h in head[2]]
    cols = {v: sub.index(k) for k, v in CARE.items() if k in sub}
    cols["general_anesthesia"] = [_head(h) for h in head[1]].index("全身麻酔")
    cols["n_care"] = 3
    c = pd.DataFrame([[_code(r[0]), _code(r[1]), *[_num(r[i]) for i in cols.values()]] for r in body],
                     columns=[*KEY, *cols])
    # (2) 在院日数の状況：令和5年度と令和6年度の件数（令和5年度の値は、この年度の行に厚生労働省がつないだもの）
    head, body = _table(files["los"], 3)
    years = [str(h).strip() for h in head[0]]
    i5, i6 = years.index("令和5年度"), years.index("令和6年度")
    s = pd.DataFrame([[_code(r[0]), _code(r[1]), _num(r[i5]), _num(r[i6])] for r in body],
                     columns=[*KEY, "discharges_r5", "n_los"])
    out = t.merge(m[[*KEY, "n_all", *MDC]], on=KEY, how="outer", validate="1:1")
    out = out.merge(c, on=KEY, how="outer", validate="1:1").merge(s, on=KEY, how="outer", validate="1:1")
    has = out["discharges"] > 0
    report = {
        "rows": len(out), "hospitals_with_discharges": int(has.sum()), "discharges_total": int(out["discharges"].sum()),
        "mismatch_mdc_ratio_total": int((has & (out["n_all"] != out["discharges"])).sum()),
        "mismatch_care_total": int((has & (out["n_care"] != out["discharges"])).sum()),
        "mismatch_los_total": int((has & (out["n_los"] != out["discharges"])).sum()),
        "blank_where_zero": int((~has & out["n_all"].isna() & out["n_care"].isna()).sum()),
        "mdc_ratio_max_rounding": round(off, 6),
        "mdc_sum_mismatch": int((has & (out[MDC].sum(axis=1) != out["discharges"])).sum()),
    }
    for col in [*MDC, *CARE.values()]:
        out[col] = out[col].where(has, 0)
    out = out.drop(columns=["n_all", "n_care", "n_los"])
    for col in [*COUNT_COLS, "discharges_r5"]:
        out[col] = out[col].round().astype("Int64")
    return out, report


def parse_dataset(ds: dict):
    from .fetch import raw_path

    files = {fs["key"]: raw_path(ds["id"], fs) for fs in ds["files"]}
    ov, mg, report = parse_overview(files["overview"])
    df = ov
    if "exclusions" in files:
        counts, rep = parse_counts(files)
        if set(map(tuple, counts[KEY].to_numpy())) != set(map(tuple, ov[KEY].to_numpy())):
            raise ValueError("施設概要表と件数の表で、病院（告示番号・通番）がそろっていません")
        df = ov.merge(counts, on=KEY, how="left", validate="1:1")
        report["counts"] = rep
        bad = {k: v for k, v in rep.items() if k.startswith(("mismatch", "mdc_sum")) and v}
        if bad:
            print(f"  注意: 表どうしの件数が合わない病院 {bad}")
        print(f"  件数のある病院 {rep['hospitals_with_discharges']:,}、分析対象の退院患者 {rep['discharges_total']:,}件")
    print(f"  {len(df):,}行（告示番号が2行の病院 {report['kokuji_duplicated']}）、合併・分割 {report['merger_events']}件")
    for c in report["merger_tsuban_corrected"]:
        print(f"  合併分割の表の通番を直した：{c}")
    return df, report, {"mergers": mg}


# ---- 指標で使う処理 ---------------------------------------------------------------

def load(dataset_id: str, sample: bool = False) -> tuple[pd.DataFrame, pd.DataFrame]:
    """変換後の表（1行1病院の行）と、合併分割の表。"""
    if sample:
        df = pd.read_csv(paths.FIXTURES / SAMPLE[dataset_id], dtype=str, encoding="utf-8-sig", keep_default_na=False,
                         na_values=[""])
        mg = pd.read_csv(paths.FIXTURES / SAMPLE_MERGERS[dataset_id], dtype=str, encoding="utf-8-sig")
        mg["event"] = mg["event"].astype(int)
        for c in ["months", *[c for c in [*COUNT_COLS, "discharges_r5"] if c in df.columns]]:
            df[c] = pd.to_numeric(df[c]).astype("Int64")
        return df, mg
    df = pd.read_parquet(paths.PROCESSED / f"{dataset_id}.parquet")
    mg = pd.read_parquet(paths.PROCESSED / f"{dataset_id}__mergers.parquet")
    return df, mg


def merger_groups(df: pd.DataFrame, mg: pd.DataFrame) -> pd.DataFrame:
    """行ごとの、まとまりの番号（entity：存続病院の告示番号）と合併・分割の印。

    合併：その出来事に出てくる行（合併前の病院と合併後の病院）を、合併後の告示番号の1つのまとまりにする。
    分割：行はそのまま（分割前の病院は12か月分を出し、分割で新しくできた病院は分割後の月だけを出す）で、印だけ付ける。
    """
    out = df[KEY].copy()
    out["entity"] = out["kokuji"]
    out["change"] = ""
    for _ev, g in mg.groupby("event"):
        kind, date = g["kind"].iloc[0], g["date"].iloc[0]
        keys = set(zip(g["kokuji"], g["tsuban"], strict=True))
        hit = out[KEY].apply(tuple, axis=1).isin(keys)
        if kind == "合併":
            after = g[g["side"] == "after"]["kokuji"].unique()
            if len(after) != 1:
                raise ValueError(f"合併（{date}）の合併後の病院が1つではありません")
            absorbed = g[(g["side"] == "before") & (g["kokuji"] != after[0])]["facility_name"].tolist()
            out.loc[hit, "entity"] = after[0]
            out.loc[hit, "change"] = f"合併（{date}）" + (f"：{'・'.join(absorbed)}の件数を含む" if absorbed else "")
        else:
            out.loc[hit, "change"] = f"{kind}（{date}）"
    return out


def entities(df: pd.DataFrame, mg: pd.DataFrame) -> pd.DataFrame:
    """1行1病院（合併のまとまりは1行）にし、年換算する。

    列：kokuji（存続病院の告示番号）・tsuban・facility_name・code5・pref_code・hospital_type・months・change（合併・分割の印）・
    annual_factor（年換算の倍率）・discharges_reported（報告どおりの件数）・COUNT_COLS（年換算後）・per_month・
    annualized（年換算したか）・members（元の行の数）
    """
    g = merger_groups(df, mg)
    d = df.merge(g, on=KEY, validate="1:1")
    rows = []
    for ent, x in d.groupby("entity", sort=True):
        merged = x["change"].str.startswith("合併").any()
        if len(x) > 1 and not merged:
            raise ValueError(f"告示番号 {ent} の行が2つあるが、合併の表にない")
        own = x[x["kokuji"] == ent]
        main = own[own["tsuban"] == "-"] if merged and (own["tsuban"] == "-").any() else own
        main = main.iloc[0]
        sums = x[[c for c in COUNT_COLS if c in x.columns]].sum(min_count=1)
        m = int(min(12, own["months"].fillna(0).sum())) if merged else x["months"].iloc[0]
        rows.append({
            "kokuji": ent, "tsuban": "・".join(t for t in x["tsuban"] if t != "-") or "-",
            "facility_name": main["facility_name"], "municipality_code": main["municipality_code"],
            "hospital_type": main["hospital_type"], "months": m, "change": x["change"].iloc[0], "members": len(x),
            **sums.to_dict(),
        })
    e = pd.DataFrame(rows)
    e["months"] = pd.to_numeric(e["months"]).astype("Int64")
    for c in COUNT_COLS:
        e[c] = pd.to_numeric(e[c]).astype("Float64").fillna(0)
    e["discharges_reported"] = e["discharges"].round().astype("Int64")
    # 年換算：合併・分割の印がなく、提出月数が1〜11で、件数のある病院だけ
    m = e["months"].astype("Float64")
    partial = (e["change"] == "") & m.between(1, 11) & (e["discharges"] > 0)
    e["annual_factor"] = (12 / m).where(partial, 1.0).astype(float)
    e["annualized"] = partial
    unknown = (e["change"] == "") & (m.isna() | (m == 0)) & (e["discharges"] > 0)
    e.loc[unknown, "change"] = "提出月数が不明（年換算していない）"
    for c in COUNT_COLS:
        e[c] = (e[c] * e["annual_factor"]).round().astype("Int64")
    e["per_month"] = (e["discharges_reported"].astype("Float64") / m.where(m > 0)).round(1)
    e.loc[e["change"].str.startswith("合併"), "per_month"] = (e["discharges_reported"] / 12).round(1)
    code5 = e["municipality_code"].map(areas.safe_code5)
    e["code5"], _ = areas.to_current(code5)
    e["pref_code"] = e["code5"].str[:2]
    return e


def link_previous(e6: pd.DataFrame, df6: pd.DataFrame, r5: pd.DataFrame, mg5: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """令和5年度とつなぐ（令和6年度の通番＝令和5年度の告示番号）。

    令和5年度の件数は、令和6年度の在院日数の表の「令和5年度」の列（discharges_r5）。令和5年度の提出月数で年換算する。
    増減を比べる病院（in_panel）は、両年度に件数の報告があり、どちらの年度にも合併・分割がなく、令和5年度の行が1つに決まるもの。
    """
    e = e6.copy()
    g5 = merger_groups(r5, mg5)
    r5 = r5.merge(g5, on=KEY, validate="1:1")
    dup5 = r5["kokuji"].duplicated(keep=False)
    k5 = r5[~dup5].set_index("kokuji")
    row6 = df6.set_index("kokuji")
    old = areas.former_codes()

    def _current(code) -> str | None:  # 古い市区町村コード（浜松市の旧区など）はいまのコードに読み替えて比べる
        c = areas.safe_code5(code)
        return old.get(c, c) if c else None

    rec = []
    for _, x in e.iterrows():
        r = {"kokuji": x["kokuji"], "link": ""}
        if x["change"].startswith(("合併", "分割")):
            r["link"] = "合併・分割（令和6年度）"
        elif x["change"]:
            r["link"] = x["change"]
        elif x["tsuban"] == "-":
            r["link"] = "令和6年度から参加"
        elif x["tsuban"] not in k5.index:
            r["link"] = "令和5年度の行が1つに決まらない" if x["tsuban"] in set(r5["kokuji"]) else "令和5年度の表にない"
        else:
            p = k5.loc[x["tsuban"]]
            if p["change"]:
                r["link"] = "合併・分割（令和5年度）"
            elif pd.isna(p["months"]) or p["months"] == 0:
                r["link"] = "令和5年度の提出月数が0"
            else:
                n5 = row6.loc[x["kokuji"], "discharges_r5"]
                n5 = 0 if pd.isna(n5) else int(n5)
                f5 = 12 / int(p["months"])
                r |= {"link": "つながる", "months_r5": int(p["months"]), "discharges_r5_reported": n5,
                      "dpc_discharges_r5": round(n5 * f5), "name_r5": p["facility_name"],
                      "same_name": norm_name(p["facility_name"]) == norm_name(x["facility_name"]),
                      "same_place": _current(p["municipality_code"]) == _current(x["municipality_code"])}
        rec.append(r)
    lk = pd.DataFrame(rec)
    e = e.merge(lk, on="kokuji", how="left", validate="1:1")
    for c in ("months_r5", "discharges_r5_reported", "dpc_discharges_r5"):
        e[c] = pd.to_numeric(e[c]).astype("Int64") if c in e.columns else pd.array([pd.NA] * len(e), dtype="Int64")
    for c in ("same_name", "same_place"):
        e[c] = e[c].astype(object) if c in e.columns else None
    e["in_panel"] = (e["link"] == "つながる") & ((e["discharges"] > 0) | (e["dpc_discharges_r5"] > 0))
    v6, v5 = e["discharges"].astype("Float64"), e["dpc_discharges_r5"].astype("Float64")
    e["change_pct"] = ((v6 / v5.where(v5 > 0) - 1) * 100).where(e["in_panel"]).round(1)
    linked = e["link"] == "つながる"
    report = {"links": e["link"].value_counts().to_dict(),
              "different_name": int((linked & ~e["same_name"].fillna(True).astype(bool)).sum()),
              "different_place": int((linked & ~e["same_place"].fillna(True).astype(bool)).sum()),
              "panel": int(e["in_panel"].sum())}
    return e, report


def load_hospitals(sample: bool = False) -> tuple[pd.DataFrame, list[str]]:
    """令和6年度の病院（合併のまとまりは1行、年換算済み）に、令和5年度とのつなぎを付けた表と注記。"""
    df6, mg6 = load(R6, sample)
    df5, mg5 = load(R5, sample)
    e = entities(df6, mg6)
    e, rep = link_previous(e, df6, df5, mg5)
    notes = []
    merged = e[e["change"].str.startswith("合併")]
    if len(merged):
        notes.append(f"合併した病院 {len(merged)}（{'・'.join(merged['facility_name'])}）は、合併の前後の行を合算し、年換算していない")
    ann = e[e["annualized"]]
    if len(ann):
        notes.append(f"提出月数が12に満たない病院 {len(ann)} を年換算した（報告どおりの件数 {int(ann['discharges_reported'].sum()):,}件 → "
                     f"{int(ann['discharges'].sum()):,}件）")
    links = rep["links"]
    notes.append(f"令和5年度とつながる病院 {links.get('つながる', 0):,}（増減を比べる病院 {rep['panel']:,}。病院名が違う {rep['different_name']}・"
                 f"所在地の市区町村コードが違う {rep['different_place']} を含む）。つながらない：" +
                 "、".join(f"{k} {v}" for k, v in links.items() if k != "つながる"))
    return e, notes


def masked_mdc(e: pd.DataFrame) -> pd.DataFrame:
    """医療機関の単位で出す MDC別の件数（年換算の前の件数が10件未満なら欠損）。"""
    out = e[MDC].copy()
    raw = e[MDC].astype("Float64").div(e["annual_factor"], axis=0).round()
    for c in MDC:
        out[c] = out[c].where(raw[c] >= MASK_BELOW)
    return out
