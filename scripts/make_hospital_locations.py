"""急性期病院A・Bの目安の病院の位置の表（reference/acute_hospital_locations.csv）を作る。

到達圏（chiiki_od.drive_time）に使う。病床機能報告には座標がなく、医療情報ネットの番号ともつながらないので、
市区町村と病院の名前で、医療情報ネットのオープンデータ（病院・施設票）の座標につなぐ。

    chiiki-od fetch iryo_joho_hospital --from-dir <フォルダ> && chiiki-od convert iryo_joho_hospital
    chiiki-od fetch kouseikyoku_todokede_ika_r8 --from-dir <フォルダ> && chiiki-od convert kouseikyoku_todokede_ika_r8
    python scripts/make_hospital_locations.py

- 病院：site/results/ambulance_per_100k.facility.csv の acute_ab が A・B のもの
- 医療情報ネットは2025年6月1日時点の表を先に使い、ないものを2026年6月1日時点の表で補う
- つなぎ方：同じ市区町村で、(1) 名前が同じ、(2) 一方の名前がもう一方の末尾と同じ（法人名などの有無の違い）、
  (3) 法人名などを除いた名前が同じ、(4) 同じ都道府県で名前が同じ。どれも候補が1つに決まるときだけつなぐ
- 座標が 0 の病院（医療情報ネットに約270ある）は、住所の町丁字（site/small_area の形）の代表点を使う
- つながらない病院と、座標が住所と大きく離れている病院は、reference/hospital_location_overrides.csv に手で書く
  （iryo_id：医療情報ネットの番号。area_code：町丁字の地図のコード。どちらもなければ address から町丁字を探し、その代表点を使う）
- 住所を国土地理院の住所検索で調べた位置（reference/hospital_address_points.csv）がある病院は、それを使う
  （医療情報ネットの座標が 0 か、載っていないか、住所から大きく離れていると確かめた病院）
- 茨城県には、座標が旧測地系（日本測地系）のままとみられる病院がある（緯度・経度が秒の整数で、約450m ずれる）。
  世界測地系に直す
- 座標が、住所の町丁字から離れている距離を、列 address_gap_km に出す（町丁字が分からなければ空）
- 地方厚生局の届出受理医療機関名簿（医科）に、医療機関コードでつなぎ（つながらなければ名前で。列 todokede_match）、
  名簿の住所と同じかを列 todokede_check に書く（同じ・町が同じ・書き方か場所が違う。つながらなければ空）。位置の確かめ用で、位置には使わない
- 位置は、病床機能報告の時点（2025年7月1日）のもの。そのあと移転・統合した病院は
  reference/hospital_moves_after_202507.csv にあり、列 note に書く（位置は移る前のまま）
"""

from __future__ import annotations

import re
import unicodedata

import numpy as np
import pandas as pd

from chiiki_od import areas, drive_time, paths, transit

ORDER = ("y2025", "y2026")
AS_OF = {"y2025": "医療情報ネット 2025-06-01", "y2026": "医療情報ネット 2026-06-01"}
OVERRIDES = "hospital_location_overrides.csv"
POINTS = "hospital_address_points.csv"
MOVES = "hospital_moves_after_202507.csv"
TODOKEDE = "kouseikyoku_todokede_ika_r8"
POINT_SOURCE = "国土地理院の住所検索"
OLD_DATUM_PREF = "08"  # 座標が旧測地系のままの病院がある都道府県（茨城県）
KANJI = "〇一二三四五六七八九"


def norm(name: str) -> str:
    s = unicodedata.normalize("NFKC", name)
    s = re.sub(r"[\s・･\-‐−–—―ー()（）「」.,、。]", "", s)
    s = re.sub(r"^医(?=.*会)", "", s)
    for a, b in (("NHO", "国立病院機構"), ("JCHO", "地域医療機能推進機構"), ("厚生農業協同組合連合会", "厚生連"),
                 ("齋", "斎"), ("髙", "高"), ("﨑", "崎"), ("ヶ", "ケ"), ("昭和大学", "昭和医科大学"), ("慈惠", "慈恵"), ("けいさつ病院", "警察病院")):
        s = s.replace(a, b)
    return s


def bare(s: str) -> str:
    """法人などの名前を先頭から取る（短くなりすぎるときは取らない）。"""
    t = re.sub(r"^.*(法人|機構|連合会|厚生連|済生会支部|事業団|公社)", "", s)
    t = re.sub(r"^(社団|財団)", "", t)
    u = t.rpartition("済生会")[2]
    t = u if len(u) >= 5 else t
    return t if len(t) >= 4 else s


def link(h: pd.DataFrame, info: pd.DataFrame) -> pd.DataFrame:
    """病院ごとに、医療情報ネットの行番号（hit）とつなぎ方（match）。"""
    info = info.assign(n=info["name"].map(norm), core=info["name"].map(lambda x: bare(norm(x))), pref=info["code5"].str[:2])
    by_code, by_pref = dict(iter(info.groupby("code5"))), dict(iter(info.groupby("pref")))
    none = info.iloc[:0]
    out = []
    for r in h.itertuples():
        me, core = norm(r.facility_name), bare(norm(r.facility_name))
        c, p = by_code.get(r.code5, none), by_pref.get(r.pref_code, none)
        rules = (("名前が同じ", c, c["n"] == me),
                 ("名前の末尾が同じ", c, c["n"].map(lambda x, me=me: x.endswith(me) or (len(x) >= 4 and me.endswith(x)))),
                 ("法人名などを除いた名前が同じ", c, (c["core"] == core) | c["n"].str.endswith(core)),
                 ("名前が同じ（市区町村は違う）", p, p["n"] == me))
        found = (None, None)
        for how, d, mask in rules:
            for src in ORDER:
                hit = d.index[np.asarray(mask, dtype=bool) & (d["source"] == src).to_numpy(dtype=bool)]
                if len(hit) == 1 and found[0] is None:
                    found = (hit[0], how)
        out.append(found)
    return pd.DataFrame(out, columns=["hit", "match"], index=h.index)


class SmallAreas:
    """町丁字の地図（site/small_area）。住所の町丁字を探す。"""

    def __init__(self):
        self.cache = {}

    def table(self, pref: str):
        if pref not in self.cache:
            gpd, _ = transit._geo()
            t = gpd.read_file(paths.SITE / "small_area" / f"{pref}.topo.json", layer="areas")
            v = pd.read_csv(paths.SITE / "small_area" / f"{pref}.csv", dtype=str, encoding="utf-8-sig")
            t = t.merge(v[["code", "municipality_code", "area_name"]], left_on="id", right_on="code")
            t["nm"] = t["area_name"].fillna("").map(plain)
            self.cache[pref] = t
        return self.cache[pref]

    def find(self, code5: str, municipality: str, address: str):
        """住所の町丁字（名前がいちばん長く一致するもの）。見つからなければ None。"""
        ad, mun = plain(address), plain(municipality)
        t = self.table(code5[:2])
        c = t[t["municipality_code"] == code5]
        while mun in ad:
            ad = ad[ad.find(mun) + len(mun):]
        rest = re.sub(r"(\d+)(?=条|丁目)", lambda m: kanji(int(m.group(1))), ad)
        rest = re.sub(r"^(\D+)(\d+)(?=-|番)", lambda m: m.group(1) + kanji(int(m.group(2))) + "丁目", rest)
        hit = c[[len(x) >= 2 and rest.startswith(x) for x in c["nm"]]]
        return hit[hit["nm"].str.len() == hit["nm"].str.len().max()] if len(hit) else None


def plain(s: str) -> str:
    s = re.sub(r"\s", "", unicodedata.normalize("NFKC", s)).replace("ヶ", "ケ").replace("大字", "").replace("字", "")
    return re.sub(r"(?<=\d)[ー−‐]", "-", s)


def kanji(n: int) -> str:
    """1〜99 の漢数字。"""
    if not 0 < n < 100:
        return str(n)
    ten, one = divmod(n, 10)
    return ("" if ten == 0 else "十" if ten == 1 else KANJI[ten] + "十") + (KANJI[one] if one else "")


def gap_km(areas_hit, lat: float, lon: float) -> float:
    """点から、町丁字の形までの距離（km）。"""
    _, shapely = transit._geo()
    kx, ky = drive_time._km_per_degree(np.array([lat]))
    geom = shapely.transform(np.asarray(areas_hit.geometry.to_numpy(), dtype=object), lambda q: q * [kx[0], ky[0]])
    return round(float(shapely.distance(geom, shapely.Point(lon * kx[0], lat * ky[0])).min()), 2)


def whole_seconds(degree: pd.Series) -> pd.Series:
    """緯度・経度が、秒の整数か（旧測地系とみられる座標の見分けに使う）。"""
    sec = degree.astype(float) * 3600
    return (sec - sec.round()).abs() < 0.02


def to_jgd(lat, lon):
    """旧測地系（日本測地系）の緯度経度を、世界測地系にする（近似式。誤差は数m〜十数m）。"""
    return (lat - lat * 0.00010695 + lon * 0.000017464 + 0.0046017,
            lon - lat * 0.000046038 - lon * 0.000083043 + 0.010040)


def address_key(address: str, municipality: str) -> str:
    """住所の市区町村より後ろを、比べやすい形にする（丁目・番地・号は「-」、丁目の漢数字は数字に）。"""
    s, mun = plain(address), plain(municipality)
    while mun in s:
        s = s[s.find(mun) + len(mun):]
    s = re.sub(rf"[{KANJI}十]+(?=丁目|番)", lambda m: next((str(n) for n in range(1, 100) if kanji(n) == m.group(0)), m.group(0)), s)
    s = re.sub(r"丁目|番地の|番地|番|号|の|[‐−–—―ーｰ]", "-", s)
    return re.sub(r"-+", "-", s).strip("-")


def todokede(h: pd.DataFrame) -> pd.DataFrame:
    """地方厚生局の名簿の住所（todokede_address）と、つなぎ方（todokede_match：番号・名前。つながらなければ空）。"""
    cols = ["medical_code", "pref_code", "facility_name", "address", "beds_text"]
    k = pd.read_parquet(paths.PROCESSED / f"{TODOKEDE}.parquet", columns=cols).astype(object).drop_duplicates("medical_code")
    k["n"], k["ad"] = k["facility_name"].map(norm), k["address"].fillna("").map(plain)
    by_code = k.set_index("medical_code")["address"]
    by_pref = dict(iter(k[k["beds_text"].notna()].groupby("pref_code")))
    out = []
    for r in h.itertuples():
        if r.medical_code_ika in by_code.index:
            out.append((by_code[r.medical_code_ika], "番号"))
            continue
        p, me = by_pref[r.pref_code], norm(r.facility_name)
        hit = p[p["ad"].str.contains(plain(r.municipality_name), regex=False)
                & ((p["n"] == me) | p["n"].str.endswith(me) | p["n"].map(lambda x, me=me: len(x) >= 5 and me.endswith(x)))]
        out.append((hit.iloc[0]["address"], "名前") if len(hit) == 1 else ("", ""))
    return pd.DataFrame(out, columns=["todokede_address", "todokede_match"], index=h.index)


def main() -> None:
    f = pd.read_csv(paths.SITE / "results" / drive_time.FACILITY_RESULT, dtype=str, encoding="utf-8-sig", keep_default_na=False)
    f["target"] = f["acute_ab"].str[:1]
    h = f[f["target"].isin(["A", "B"])].rename(columns={"area_name": "facility_name"}).reset_index(drop=True)
    h["pref_code"] = h["area_code"].str[:2]
    ref = areas.koso_reference().set_index(["pref_code", "municipality_name"])["municipality_code5"]
    h["code5"] = [ref.get((p, m)) for p, m in zip(h["pref_code"], h["municipality_name"], strict=True)]
    if h["code5"].isna().any():
        raise SystemExit(f"市区町村の分からない病院があります：{h.loc[h['code5'].isna(), 'municipality_name'].tolist()}")
    info = pd.read_parquet(paths.PROCESSED / f"{drive_time.HOSPITALS}.parquet")
    for c in ("source", "name", "code5", "address"):
        info[c] = info[c].astype(object)
    h = h.join(link(h, info))
    got = info.reindex(h["hit"]).set_axis(h.index)
    h["iryo_name"], h["address"], h["lat"], h["lon"] = got["name"], got["address"].fillna(""), got["lat"], got["lon"]
    h["source"] = got["source"].map(AS_OF)
    h["note"] = ""
    old = (h["pref_code"] == OLD_DATUM_PREF) & whole_seconds(h["lat"]) & whole_seconds(h["lon"]) & (h["lat"] > 20)
    h.loc[old, "lat"], h.loc[old, "lon"] = to_jgd(h.loc[old, "lat"], h.loc[old, "lon"])
    h.loc[old, "note"] = "医療情報ネットの座標が旧測地系とみられるので、世界測地系に直した"
    points = pd.read_csv(paths.REFERENCE / POINTS, dtype={"od_facility_code": str}).set_index("od_facility_code")
    moves = pd.read_csv(paths.REFERENCE / MOVES, dtype=str).set_index("od_facility_code")
    for name, t in ((POINTS, points), (MOVES, moves)):
        if extra := sorted(set(t.index) - set(h["od_facility_code"])):
            raise SystemExit(f"{name} に、A・Bの目安の病院でないものがあります：{', '.join(extra)}")
    over = pd.read_csv(paths.REFERENCE / OVERRIDES, dtype=str, keep_default_na=False).set_index("od_facility_code")
    if extra := sorted(set(over.index) - set(h["od_facility_code"])):
        raise SystemExit(f"{OVERRIDES} に、A・Bの目安の病院でないものがあります：{', '.join(extra)}")
    small = SmallAreas()
    gaps, where = [], []
    for r in h.itertuples():
        o = over.loc[r.od_facility_code] if r.od_facility_code in over.index else None
        address = o["address"] if o is not None else r.address
        if r.od_facility_code in points.index:  # 住所を国土地理院の住所検索で調べた位置
            g = points.loc[r.od_facility_code]
            hit = small.find(r.code5, r.municipality_name, g["address"])
            h.loc[r.Index, ["lat", "lon", "address", "source", "note"]] = [
                g["lat"], g["lon"], g["address"], POINT_SOURCE, g["reason"]]
            if not r.address:
                h.loc[r.Index, "match"] = "手で確かめた"
            gaps.append(np.nan)
            where.append("・".join(hit["area_name"].unique()[:2]) if hit is not None else "")
            continue
        if o is not None and o["iryo_id"]:  # 名前ではつながらないが、医療情報ネットに載っている
            i = info[(info["iryo_id"] == o["iryo_id"]) & info["lat"].between(20, 46)].iloc[0]
            h.loc[r.Index, ["lat", "lon", "iryo_name", "address", "source", "match", "note"]] = [
                i["lat"], i["lon"], i["name"], i["address"], AS_OF[i["source"]], "手で確かめた", o["reason"]]
            hit = small.find(r.code5, r.municipality_name, i["address"])
            gaps.append(gap_km(hit, i["lat"], i["lon"]) if hit is not None else np.nan)
            where.append("・".join(hit["area_name"].unique()[:2]) if hit is not None else "")
            continue
        if o is not None and o["area_code"]:
            t = small.table(r.pref_code)
            hit = t[t["code"] == o["area_code"]]
        else:
            hit = small.find(r.code5, r.municipality_name, address) if address else None
        in_japan = 20 < r.lat < 46 and 122 < r.lon < 154  # 医療情報ネットには、座標が 0 の病院がある
        if o is not None or not in_japan:
            if hit is None or not len(hit):
                print(f"位置なし：{r.od_facility_code} {r.facility_name}（{r.municipality_name}、{'A' if r.target == 'A' else 'B'}） {address}")
                h.loc[r.Index, ["lat", "lon"]] = np.nan
                gaps.append(np.nan)
                where.append("")
                continue
            pt = hit.geometry.union_all().representative_point()
            h.loc[r.Index, ["lat", "lon", "address"]] = [pt.y, pt.x, address]
            h.loc[r.Index, "source"] = "住所の町丁字の代表点"
            h.loc[r.Index, "note"] = o["reason"] if o is not None else "医療情報ネットの座標が 0"
            if o is not None and not r.address:
                h.loc[r.Index, "match"] = "手で確かめた"
            gaps.append(np.nan)
        else:
            gaps.append(gap_km(hit, r.lat, r.lon) if hit is not None else np.nan)
        where.append("・".join(hit["area_name"].unique()[:2]) if hit is not None else "")
    h["address_area"], h["address_gap_km"] = where, gaps
    h = h.join(todokede(h))
    h["todokede_check"] = ""
    for r in h[h["todokede_match"] != ""].itertuples():
        if address_key(r.address, r.municipality_name) == address_key(r.todokede_address, r.municipality_name):
            check = "同じ"
        else:
            hit = small.find(r.code5, r.municipality_name, r.todokede_address)
            check = "町が同じ" if hit is not None and "・".join(hit["area_name"].unique()[:2]) == r.address_area else "書き方か場所が違う"
            if check == "書き方か場所が違う":
                print(f"名簿と住所が違う：{r.od_facility_code} {r.facility_name} {r.address} ／ 名簿 {r.todokede_address}")
        h.loc[r.Index, "todokede_check"] = check
    for c, m in moves.iterrows():
        i = h.index[h["od_facility_code"] == c]
        h.loc[i, "note"] = f"{m['moved']}に{m['what']}（位置は移る前）"
    miss = int(h["lat"].isna().sum())
    print(f"病院 {len(h):,}：" + "、".join(f"{k} {v:,}" for k, v in h["source"].value_counts().items()) + f"、位置なし {miss}")
    print("名簿とのつなぎ方：" + "、".join(f"{k or 'なし'} {v:,}" for k, v in h["todokede_match"].value_counts().items())
          + f"、旧測地系を直した病院 {int((h['note'].str.contains('旧測地系') & h['source'].str.startswith('医療')).sum())}")
    h[["lat", "lon"]] = h[["lat", "lon"]].astype(float).round(6)
    cols = ["od_facility_code", "facility_name", "pref_code", "municipality_name", "target", "lat", "lon", "source", "match",
            "iryo_name", "address", "address_area", "address_gap_km", "todokede_match", "todokede_check", "note"]
    out = h[cols].sort_values("od_facility_code")
    out.to_csv(paths.REFERENCE / drive_time.LOCATION_TABLE, index=False, lineterminator="\n")
    print(f"保存しました: reference/{drive_time.LOCATION_TABLE}（{len(out):,}行）")


if __name__ == "__main__":
    main()
