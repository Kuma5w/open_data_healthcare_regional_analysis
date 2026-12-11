"""令和2年国勢調査 従業地・通学地による人口・就業状態等集計 第18表（利用交通手段別 通勤者・通学者数、15歳以上）。

e-Stat のファイル（e18.xlsx）は、1行が「地域×利用交通手段」、列が常住地・従業地・通学地の内訳。
利用交通手段は複数回答なので、内訳を足しても総数にならない（「自家用車」は、ほかの手段と組み合わせて使う人も含む）。
変換では、地域ごとに1行にし、利用交通手段ごとに「常住地による」（res_*）と「従業地・通学地による」（work_*）の人数を列にする。
利用交通手段を調べるのは10年ごとの大規模調査（西暦の末尾が0の年）だけ。
"""

from __future__ import annotations

import pandas as pd

from . import codes, paths

DATASET = "census_r2_commute_mode"
SAMPLE = "census_r2_commute_mode_sample.csv"
MODES = {"00": "total", "01": "walk_only", "02": "rail", "03": "bus", "04": "company_bus", "05": "car", "06": "taxi",
         "07": "motorcycle", "08": "bicycle", "09": "other", "10": "unknown"}
RES, WORK = "0_常住地による人口", "1_従業地・通学地による人口"


def _num(v) -> float:
    """数値。「-」は皆無（0）。"""
    if str(v).strip() in ("-", "－"):
        return 0.0
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return float("nan")


def level_of(flag: str, code5: str) -> str:
    """表の地域の種類（a・1・2・3・0）を、人口の表と同じ level の名前にする。"""
    if flag == "a":
        return "national" if code5 == "00000" else "prefecture"
    if flag == "1":
        return "designated_city" if code5 in codes.designated_cities() else "aggregate"  # 東京都の特別区部（13100）は合計の行
    return "ward" if codes.is_designated_ward(code5) else "municipality"


def parse_rows(rows: list[list]) -> tuple[pd.DataFrame, dict]:
    head = [str(c).strip() for c in rows[8]]
    i_res, i_work = head.index(RES), head.index(WORK)
    i_body = next(i for i, r in enumerate(rows) if str(r[0]).strip() == "地域識別コード") + 1
    recs = {}
    for r in rows[i_body:]:
        if not str(r[2]).strip():
            continue
        code, name = str(r[2]).split("_", 1)
        mode = str(r[3]).split("_", 1)[0]
        key = code.strip()
        rec = recs.setdefault(key, {"municipality_code": key, "municipality_name": name.strip(),
                                    "pref_code": str(r[1]).split("_", 1)[0].strip(), "level": level_of(str(r[0]).strip(), key)})
        rec[f"res_{MODES[mode]}"] = _num(r[i_res])
        rec[f"work_{MODES[mode]}"] = _num(r[i_work])
    df = pd.DataFrame(recs.values())
    cols = ["municipality_code", "municipality_name", "pref_code", "level",
            *[f"res_{m}" for m in MODES.values()], *[f"work_{m}" for m in MODES.values()]]
    df = df[cols]
    units = df[df["level"].isin(["municipality", "ward"])]
    nat = df[df["level"] == "national"].iloc[0]
    report = {"areas": len(df), "levels": df["level"].value_counts().to_dict(),
              "sum_matches_national": {m: bool(abs(units[f"res_{m}"].sum() - nat[f"res_{m}"]) < 0.5) for m in MODES.values()}}
    return df, report


def parse_dataset(ds: dict):
    import python_calamine as pc

    from .fetch import raw_path

    wb = pc.CalamineWorkbook.from_path(str(raw_path(ds["id"], ds["files"][0])))
    df, report = parse_rows(wb.get_sheet_by_name(wb.sheet_names[0]).to_python(skip_empty_area=False))
    print(f"  {len(df):,}地域（{report['levels']}）")
    if bad := [m for m, ok in report["sum_matches_national"].items() if not ok]:
        print(f"  注意: 市区町村（政令市は区）の合計が全国と合わない利用交通手段：{bad}")
    return df, report


def load(sample: bool = False) -> pd.DataFrame:
    if sample:
        df = pd.read_csv(paths.FIXTURES / SAMPLE, dtype=str, encoding="utf-8-sig")
        for c in df.columns:
            if c.startswith(("res_", "work_")):
                df[c] = pd.to_numeric(df[c])
        return df
    return pd.read_parquet(paths.PROCESSED / f"{DATASET}.parquet")
