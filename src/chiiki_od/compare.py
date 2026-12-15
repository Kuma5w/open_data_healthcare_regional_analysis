"""比べる相手との差と比、ファネルプロットの範囲（結果のファイルとCSVに入れる。サイトでは計算しない）。

比の値の種類（rate・adjusted・future・area。分子 O・分母 D・scale s）について、地域ごとに次を作る。

  比べる相手並みの数（期待数）  E = 比べる相手の計（分子の合計 ÷ 分母の合計）× D
  差                          O − E（分子の単位。施設・床・事業所など）
  比                          O ÷ E（＝地域の値 ÷ 比べる相手の計）

比べる相手は、全国（national）・同じ都道府県（pref）・同じ地域類型（type。二次医療圏・構想区域だけ）。
WHO の健康格差モニタリングの手引きが勧める「絶対的な差と相対的な比の両方を示す」に当たる。

ファネルプロット（全国の計を中心に、分母の大きさに応じた範囲を描く。Spiegelhalter 2005）：

  全国の計 p（分子の合計 ÷ 分母の合計。scale を掛ける前）を中心に、
  分散 v(D) = p(1 − p) / D（割合：分子が分母を超えず p < 1）または p / D（そのほかの率）、
  範囲 p ± z √(φ v(D))（95％：z = 1.96、99.8％：z = 3.09）。
  φ は過分散の係数：z 値 (y − p) / √v を上下10％で打ち切り（winsorize）、その2乗の平均。1より小さければ1。
  病床のように、まとまって増減するもの（1つの病院で数十床）は φ が大きくなり、範囲が広がる。

  位置（funnel）：99.8％の範囲より上 2、95％より上 1、範囲内 0、95％より下 −1、99.8％より下 −2。
  値の幅が大きい（wide。少数）：全国並みの期待数（全国の計 × 分母）が 3.84（＝1.96²）未満。
  偶然の増減だけで、95％の範囲が0から全国の計の2倍まで広がる（過分散 φ を掛けない、数そのものの少なさ）。
  病床のように1つの施設でまとまって増減するものは、期待数が大きくても値が動きやすいが、この印には入らない（φ に表れる）。
  値の種類に funnel: false と書いたもの（推計人口の比など、偶然の増減で値がばらつくものではない値）は、ファネルを作らない（差と比は作る）。

  過分散が極端に大きいとき（φ が PHI_MAX＝100 を超える）は、範囲の線と位置を出さない（hidden: "overdispersion"）。
  地域の違いが「偶然の増減」の100倍を超える分散を持つということで、範囲を φ で広げても、線の内か外かに意味がなくなるため。
  分子が人口・世帯の指標（60分以内に住む人の割合など。φ は数千〜十数万）や、病院単位でまとまって動く病床数・件数（φ は数百〜数千）が当たる。
  φ は単位ごと・値の種類ごとに決まるので、同じ指標でも、出る単位と出ない単位がある。値の幅が大きい（wide。少数）の印は φ に関わらないので残す。
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

Z95, Z998 = 1.959964, 3.090232
REFS = {"national": "全国", "pref": "同じ都道府県", "type": "同じ地域類型"}
POSITIONS = {2: "99.8％の範囲より上", 1: "95％の範囲より上", 0: "範囲内", -1: "95％の範囲より下", -2: "99.8％の範囲より下"}
WIDE_EXPECTED = Z95**2  # 全国並みの期待数がこれ未満なら「値の幅が大きい」（3.84）
CURVE_POINTS = 60
PHI_MAX = 100.0  # 過分散の係数がこれを超えたら、ファネルの範囲と位置を出さない（2026-12 に決めた）
HIDDEN_OVERDISPERSION = "overdispersion"


def _r(x, digits: int):
    if x is None or (isinstance(x, float) and not math.isfinite(x)) or pd.isna(x):
        return None
    return round(float(x), digits)


def ratio_parts(m: dict) -> tuple[str, str, float] | None:
    """比の値の種類の分子・分母・scale（results.measures の項目から）。比でなければ None。"""
    if m.get("kind") not in ("rate", "adjusted", "future", "area"):
        return None
    if not (m.get("numerator") and m.get("denominator") and m.get("scale")):
        return None
    return m["numerator"], m["denominator"], float(m["scale"])


def _rate(df: pd.DataFrame, num: str, den: str) -> float | None:
    n, d = float(df[num].sum()), float(df[den].sum())
    return n / d if d > 0 else None


def references(df: pd.DataFrame, value: str, num: str, den: str, area_code: str,
               types: dict[str, str] | None) -> dict[str, pd.Series]:
    """比べる相手ごとの計（scale を掛ける前の率）を、地域ごとに並べる。値のない地域は計に入れない。"""
    ok = df[df[value].notna() & df[num].notna() & df[den].notna()]
    code = df[area_code]
    res = {"national": pd.Series(_rate(ok, num, den), index=df.index, dtype="float64")}
    pref = {k: _rate(g, num, den) for k, g in ok.groupby(ok[area_code].str[:2])}
    res["pref"] = code.str[:2].map(pref).astype("float64")
    if types:
        t = code.map(types)
        by = {k: _rate(g, num, den) for k, g in ok.groupby(ok[area_code].map(types))}
        res["type"] = t.map(by).astype("float64")
    return res


def compare(df: pd.DataFrame, m: dict, area_code: str, unit: str, types: dict[str, str] | None,
            digits: int) -> dict | None:
    """1つの値の種類の、比べる相手ごとの期待数・差・比（行の並び）。"""
    parts = ratio_parts(m)
    if not parts:
        return None
    num, den, _ = parts
    value = m["column"]
    refs = references(df, value, num, den, area_code, types)
    if unit == "prefecture":
        refs.pop("pref", None)  # 都道府県の単位では、同じ都道府県と比べる意味がない
    o = df[num].astype("float64")
    d = df[den].astype("float64")
    has = df[value].notna() & o.notna() & d.notna()
    out = {}
    for ref, rate in refs.items():
        e = (rate * d).where(has)
        diff = (o - e).where(has)
        ratio = (o / e.where(e > 0)).where(has)
        out[ref] = {
            "expected": [_r(x, 1) for x in e],
            "diff": [_r(x, 1) for x in diff],
            "ratio": [_r(x, 2) for x in ratio],
        }
    return out


def overdispersion(z: np.ndarray, trim: float = 0.1) -> float:
    """過分散の係数 φ（z 値を上下 trim で打ち切った2乗の平均。1より小さければ1）。"""
    z = z[np.isfinite(z)]
    if len(z) < 10:
        return 1.0
    lo, hi = np.quantile(z, [trim, 1 - trim])
    w = np.clip(z, lo, hi)
    return max(1.0, float(np.mean(w**2)))


def funnel(df: pd.DataFrame, m: dict, digits: int) -> dict | None:
    """全国の計を中心にしたファネルプロットの範囲と、地域ごとの位置・値の幅。"""
    parts = ratio_parts(m)
    if not parts:
        return None
    num, den, scale = parts
    value = m["column"]
    o = pd.to_numeric(df[num], errors="coerce").astype("float64")
    d = pd.to_numeric(df[den], errors="coerce").astype("float64")
    ok = df[value].notna() & o.notna() & d.notna() & (d > 0)
    if ok.sum() < 3:
        return None
    p = float(o[ok].sum() / d[ok].sum())
    if p <= 0:
        return None
    binom = p < 1 and bool((o[ok] <= d[ok]).all())
    var1 = p * (1 - p) if binom else p  # 分母1あたりの分散
    y = o / d
    z = ((y - p) / np.sqrt(var1 / d)).where(ok)
    phi = overdispersion(z.to_numpy(dtype=float))

    def band(dd, zz):
        h = zz * np.sqrt(phi * var1 / dd)
        lo, hi = np.maximum(p - h, 0), p + h
        if binom:
            hi = np.minimum(hi, 1)
        return lo, hi

    lo95, hi95 = band(d, Z95)
    lo998, hi998 = band(d, Z998)
    pos = pd.Series(0, index=df.index, dtype="Int64")
    pos[y > hi95] = 1
    pos[y > hi998] = 2
    pos[y < lo95] = -1
    pos[y < lo998] = -2
    pos = pos.where(ok)
    wide = (p * d < WIDE_EXPECTED).where(ok)
    grid = np.geomspace(float(d[ok].min()), float(d[ok].max()), CURVE_POINTS)
    g_lo95, g_hi95 = band(grid, Z95)
    g_lo998, g_hi998 = band(grid, Z998)
    prec = digits + 2
    s = lambda a: [_r(x * scale, prec) for x in a]  # noqa: E731
    return hide_if_overdispersed({
        "center": _r(p * scale, prec),
        "phi": _r(phi, 2),
        "model": "binomial" if binom else "poisson",
        "denominator": den,
        "curve": {"den": [_r(x, 3) for x in grid], "lo95": s(g_lo95), "hi95": s(g_hi95), "lo998": s(g_lo998), "hi998": s(g_hi998)},
        "position": [None if pd.isna(x) else int(x) for x in pos],
        "wide": [None if pd.isna(x) else bool(x) for x in wide],
    })


def hide_if_overdispersed(f: dict) -> dict:
    """過分散の係数（結果に書く、小数2桁に丸めた値）が PHI_MAX を超えるファネルから、範囲の線と位置を外す。

    少数の印（wide）は φ に関わらないので残す。すでに外してあるものと、PHI_MAX 以下のものは、そのまま返す。
    結果のファイルにあるファネルにも同じ規則を当てられるように、ファネルの計算（funnel）から分けてある。
    """
    if f.get("hidden") or f["phi"] <= PHI_MAX:
        return f
    keep = {k: f[k] for k in ("center", "phi", "model", "denominator")}
    return {**keep, "hidden": HIDDEN_OVERDISPERSION, "phi_max": PHI_MAX, "position": [None] * len(f["position"]), "wide": f["wide"]}


def view_parts(df: pd.DataFrame, ms: list[dict], area_code: str, unit: str,
               types: dict[str, str] | None) -> dict:
    """結果のファイルの views[単位].compare（値の種類の列ごと）。"""
    res = {}
    for m in ms:
        c = compare(df, m, area_code, unit, types, m["digits"])
        f = funnel(df, m, m["digits"]) if m.get("funnel", True) else None
        if c or f:
            res[m["column"]] = {"refs": c or {}, "funnel": f}
    return res


def long_table(view: dict, labels: dict[str, str] | None = None) -> pd.DataFrame:
    """結果のファイルの1つの単位（views[単位]）から、ダウンロード用の縦長の表（地域 × 値の種類 × 比べる相手）を作る。

    列：area_code、area_name、measure、measure_label、value、reference（national・pref・type）、reference_label、
        reference_group（都道府県コード・地域類型）、expected（比べる相手並みの数）、difference（差）、ratio（比）、
        funnel_position（全国のファネルでの位置。全国の行だけ）、wide_interval（値の幅が大きい。全国の行だけ）
    """
    cols = [c["name"] for c in view["columns"]]
    df = pd.DataFrame(view["rows"], columns=cols)
    code, name = df.iloc[:, 0].astype(str), df.iloc[:, 1]
    groups = (view.get("groups") or {}).get("area_type") or {}
    of, tl = groups.get("of") or {}, labels or groups.get("labels") or {}
    rows = []
    for m in view["measures"]:
        part = (view.get("compare") or {}).get(m["column"])
        if not part:
            continue
        f = part.get("funnel") or {}
        for ref, arr in part["refs"].items():
            for i in range(len(df)):
                if arr["expected"][i] is None:
                    continue
                c = code.iat[i]
                rows.append({
                    "area_code": c, "area_name": name.iat[i], "measure": m["column"], "measure_label": m["label"],
                    "value": df[m["column"]].iat[i], "reference": ref, "reference_label": REFS[ref],
                    "reference_group": c[:2] if ref == "pref" else tl.get(of.get(c), of.get(c)) if ref == "type" else "全国",
                    "expected": arr["expected"][i], "difference": arr["diff"][i], "ratio": arr["ratio"][i],
                    "funnel_position": f["position"][i] if ref == "national" and f else None,
                    "wide_interval": f["wide"][i] if ref == "national" and f else None,
                })
    out = pd.DataFrame(rows)
    if not out.empty:
        out["funnel_position"] = out["funnel_position"].astype("Int64")
        out["wide_interval"] = out["wide_interval"].astype("boolean")
    return out


def wide_table(view: dict, ref: str = "national") -> pd.DataFrame:
    """値の種類を横に並べた表（地域ごとに1行）。サイトの「値の種類を並べて見る」と同じ形。

    列：area_code、area_name、値の種類ごとに <値の列>（値）と、比の値の種類なら <値の列>__ratio（比べる相手との比）。
    比べる相手との比が1以上か未満かで、2つの値の種類の散布図を4つに分けられる（区切りは比べる相手の計）。
    """
    cols = [c["name"] for c in view["columns"]]
    df = pd.DataFrame(view["rows"], columns=cols)
    out = pd.DataFrame({"area_code": df.iloc[:, 0].astype(str), "area_name": df.iloc[:, 1]})
    for m in view["measures"]:
        out[m["column"]] = df[m["column"]]
        arr = ((view.get("compare") or {}).get(m["column"]) or {}).get("refs", {}).get(ref)
        if arr:
            out[f"{m['column']}__ratio"] = pd.array(arr["ratio"], dtype="Float64")
    return out
