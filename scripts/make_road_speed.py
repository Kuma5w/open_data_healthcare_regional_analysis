"""reference/road_speed_r3_area.csv（市区町村ごとの道路の速さ）と reference/motorway_km_r3.csv（自動車専用道路の長さ）を作る。

もとのデータ：国土交通省「令和3年度 全国道路・街路交通情勢調査」一般交通量調査 箇所別基本表（都道府県ごとの CSV、kasyo01.csv〜kasyo47.csv）
https://www.mlit.go.jp/road/census/r3/

    python scripts/make_road_speed.py <kasyo01.csv〜kasyo47.csv を置いたフォルダ>

- road_speed_r3_area.csv：市区町村 × 道路の種類（national 一般国道、prefectural 都道府県道、municipal 政令指定都市の一般市道）×
  沿道状況（built_up 1：人口集中地区、0：それ以外）ごとの、調べた道の長さ（km）・所要時間の合計（分）・速さ（kmh）。
  自動車専用道路は除く。所要時間は、昼間（非混雑時）の上り・下りの旅行速度（合計）の調和平均から求める。片方しかなければ、その値
- motorway_km_r3.csv：「自動車専用道路の別」が 1 の区間の、市区町村 × 道路種別 × 路線名ごとの長さと速さ
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
ROAD = {"3": "national", "4": "prefectural", "5": "prefectural", "6": "prefectural", "7": "municipal"}
UP, DOWN = "昼間（非混雑時）／上り／旅行速度／合計（ｋｍ／ｈ）", "昼間（非混雑時）／下り／旅行速度／合計（ｋｍ／ｈ）"
COLS = {"市区町村コード": "municipality_code", "道路種別": "road_type", "自動車専用道路の別": "motorway", "路線名": "route_name",
        "区間延長（ｋｍ）": "km", UP: "up", DOWN: "down", "代表沿道状況": "roadside"}


def read(folder: Path) -> pd.DataFrame:
    files = sorted(folder.glob("kasyo[0-9][0-9].csv"))
    frames = []
    for f in files:
        d = pd.read_csv(f, encoding="cp932", dtype=str, usecols=lambda c: c in COLS)
        if missing := set(COLS) - set(d.columns):
            raise SystemExit(f"{f.name}: 列 {sorted(missing)} がありません")
        frames.append(d.rename(columns=COLS))
    if not frames:
        raise SystemExit(f"{folder} に kasyo01.csv などがありません")
    d = pd.concat(frames, ignore_index=True)
    d = d[d["municipality_code"].notna()]
    d["municipality_code"] = d["municipality_code"].str.strip().str.zfill(5)
    for c in ("km", "up", "down"):
        d[c] = pd.to_numeric(d[c], errors="coerce")
    up, down = d["up"].where(d["up"] > 0), d["down"].where(d["down"] > 0)
    kmh = (2 / (1 / up + 1 / down)).fillna(up).fillna(down)
    d["minutes"] = np.where(d["km"] > 0, d["km"] / kmh * 60, np.nan)
    return d


def main() -> None:
    d = read(Path(sys.argv[1]))
    s = d[(d["motorway"] != "1") & d["road_type"].isin(list(ROAD)) & d["minutes"].notna()].copy()
    s["road"], s["built_up"] = s["road_type"].map(ROAD), s["roadside"].isin(["1", "2"]).astype(int)
    t = s.groupby(["municipality_code", "road", "built_up"], as_index=False)[["km", "minutes"]].sum()
    t["km"], t["minutes"] = t["km"].round(1), t["minutes"].round(2)
    t["kmh"] = (t["km"] / t["minutes"] * 60).round(1)
    t.to_csv(ROOT / "reference" / "road_speed_r3_area.csv", index=False, lineterminator="\n")

    m = d[d["motorway"] == "1"].copy()
    m["route_name"] = m["route_name"].str.strip()
    m["km_timed"] = m["km"].where(m["minutes"].notna())
    g = m.groupby(["municipality_code", "road_type", "route_name"], as_index=False)[["km", "km_timed", "minutes"]].sum()
    g["kmh"] = (g["km_timed"] / g["minutes"] * 60).round(1)
    g["km"] = g["km"].round(1)
    g[["municipality_code", "road_type", "route_name", "km", "kmh"]].to_csv(ROOT / "reference" / "motorway_km_r3.csv", index=False, lineterminator="\n")
    print(f"市区町村の速さ {len(t):,}行（{t['municipality_code'].nunique():,}市区町村）、自動車専用道路 {g['km'].sum():,.0f}km")


if __name__ == "__main__":
    main()
