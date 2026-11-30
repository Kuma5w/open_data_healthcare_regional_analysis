"""地図の境界（国土数値情報 行政区域 N03）から、サイトの地図に使う TopoJSON を作る。

1つの TopoJSON に、境界線を共有する5つの層を入れる。

| 層 | 地域 | コード |
|---|---|---|
| municipality_ward | 市区町村（政令市は区） | 5桁の市区町村コード |
| municipality | 市区町村（政令市は市にまとめる） | 5桁（政令市は市のコード） |
| secondary_medical_area | 二次医療圏（reference/koso_kuiki.csv の二次医療圏で市区町村をまとめる） | 4桁の二次医療圏コード |
| koso_kuiki | 構想区域（reference/koso_kuiki.csv で市区町村をまとめる） | 4桁の構想区域コード |
| prefecture | 都道府県 | 2桁 |

各地物の属性は code・name・pref（都道府県コード2桁）。

簡略化と変換には mapshaper（Node.js のツール）を使う。PATH にあればそれを、なければ
npx で決まった版を使う。元データ・道具の版・設定・元ファイルの SHA-256 を、
TopoJSON と同じ場所の <名前>.meta.json に書く。
"""

from __future__ import annotations

import csv
import json
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from . import codes, manifest, paths

MAPSHAPER = "mapshaper@0.6.121"
SOURCE = {
    "title": "国土数値情報（行政区域データ）",
    "publisher": "国土交通省",
    "source_page": "https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-N03-2026.html",
    "file": "N03-20260101_GML.zip（全国、世界測地系、765.94MB）",
    # 公表ページではダウンロード欄がアイコンだけで、リンク先を本文から確かめられなかった。メタデータの置き場所と同じ規則で書いたもの
    "url": "https://nlftp.mlit.go.jp/ksj/gml/data/N03/N03-2026/N03-20260101_GML.zip",
    "as_of": "令和8年1月1日",
    "license": "CC BY 4.0（使用許諾条件「オープンデータ（CC_BY_4.0）」）",
    "original": "原典：国土地理院「数値地図（国土基本情報）」「地理院タイル」、総務省「全国地方公共団体コード一覧」（測量法に基づく国土地理院長承認（複製）R 7JHf 351）",
    "checked": "2026-11-26 に公表ページでファイル名・容量・使用許諾条件を確認",
}
ATTRIBUTION = "出典：国土交通省「国土数値情報（行政区域データ）」（令和8年1月1日時点）を加工して作成"
DEFAULTS = {"interval_m": 200, "min_island_km2": 2, "quantization": 100000}
LAYERS = ("municipality_ward", "municipality", "secondary_medical_area", "koso_kuiki", "prefecture")
# 指標の集計単位（unit_of_analysis）ごとに、地図に使える層。サイトと chiiki-od check が同じ表を使う。
# ここにない単位（医療機関・病棟）は地図を出さない。二次医療圏は構想区域とコードの多くが
# 同じだが境界が違う地域（秋田県・三重県）があるため、構想区域の層で代用せず、専用の層を使う
UNIT_LAYERS = {
    "municipality": ["municipality", "municipality_ward"],
    "designated_city_ward": ["municipality_ward"],
    "secondary_medical_area": ["secondary_medical_area"],
    "koso_kuiki": ["koso_kuiki"],
    "prefecture": ["prefecture"],
}
# 結果の地域コードのうち、この割合以上が境界にあれば地図を出す（サイトと同じ基準）
MIN_MATCH = 0.9
UNIT_NAMES = {"municipality": "市区町村", "designated_city_ward": "政令市の区", "secondary_medical_area": "二次医療圏",
              "koso_kuiki": "構想区域", "prefecture": "都道府県", "facility": "医療機関", "ward_unit": "病棟"}


def mapshaper_cmd() -> list[str]:
    exe = shutil.which("mapshaper")
    if exe:
        return [exe]
    npx = shutil.which("npx")
    if not npx:
        raise RuntimeError("mapshaper も npx も見つかりません。Node.js を入れてから `npm install -g mapshaper` してください")
    return [npx, "--yes", MAPSHAPER]


def find_shapefile(src: Path, workdir: Path) -> tuple[Path, list[Path]]:
    """src（N03 の zip か .shp）から市区町村界のシェープファイルを探す。zip なら必要な部分だけ展開する。

    返す値：(.shp のパス, SHA-256 を記録するファイルの一覧)
    """
    src = Path(src)
    pat = re.compile(r"N03-\d{8}\.(shp|dbf|shx|prj|cpg)$")
    if src.suffix.lower() == ".zip":
        with zipfile.ZipFile(src) as z:
            members = [m for m in z.namelist() if pat.search(Path(m).name)]
            if not any(m.endswith(".shp") for m in members):
                raise FileNotFoundError(f"{src.name} に N03-YYYYMMDD.shp がありません")
            for m in members:
                dest = workdir / Path(m).name
                with z.open(m) as r, open(dest, "wb") as w:
                    shutil.copyfileobj(r, w)
        shp = next(workdir.glob("*.shp"))
        return shp, [src]
    if src.suffix.lower() != ".shp":
        raise ValueError(f"N03 の zip か .shp を指定してください: {src}")
    parts = [p for p in sorted(src.parent.glob(src.stem + ".*")) if pat.search(p.name)]
    if not any(p.suffix == ".dbf" for p in parts):
        raise FileNotFoundError(f"{src.with_suffix('.dbf').name} がありません")
    return src, parts


def build_lookup(attrs: list[dict], koso: list[dict], designated: list[dict]) -> tuple[list[dict], dict]:
    """N03 の属性（N03_001 都道府県名・N03_004 市区町村名・N03_005 政令市の区名・N03_007 コード）から、
    コードごとの対応（政令市の市・構想区域）を作る。所属未定地（末尾000）は除く。

    返す値：(対応表の行, 照合の記録)
    """
    city_of = {(r["pref_name"], r["city_name"]): r["code5"] for r in designated}
    koso_of = {r["municipality_code5"]: r for r in koso}
    rows, seen = [], set()
    unknown_cities = set()
    for a in attrs:
        code = a["N03_007"]
        if not code or code in seen or code.endswith("000"):
            continue
        seen.add(code)
        ward = a.get("N03_005") or ""
        city = code
        if ward:
            city = city_of.get((a["N03_001"], a["N03_004"]), "")
            if not city:
                unknown_cities.add(f"{a['N03_001']}{a['N03_004']}")
        k = koso_of.get(code, {})
        rows.append({
            "code": code,
            "name": a["N03_004"] + ward,
            "pref": code[:2],
            "city": city,
            "city_name": a["N03_004"],
            "koso": k.get("koso_kuiki_code", ""),
            "koso_name": k.get("koso_kuiki_name", ""),
            "secondary": k.get("secondary_area_code", ""),
            "secondary_name": k.get("secondary_area_name", ""),
        })
    in_n03 = {r["code"] for r in rows}
    check = {
        "n03_codes": len(rows),
        "n03_without_koso": sorted(r["code"] + " " + r["name"] for r in rows if not r["koso"]),
        "koso_without_n03": sorted(c for c in koso_of if c not in in_n03),
        "unknown_designated_cities": sorted(unknown_cities),
    }
    return rows, check


def _read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _write_csv(path: Path, rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def summarize(topo: dict) -> dict:
    """TopoJSON の層ごとの地物の数と、形のない地物（簡略化で消えたもの）を数える。"""
    out = {}
    for name in LAYERS:
        geoms = topo["objects"][name]["geometries"]
        empty = [g["properties"]["code"] for g in geoms if not g.get("arcs")]
        out[name] = {"features": len(geoms), "empty": empty}
    return out


def build(src: str | Path, out_dir: Path | None = None, name: str | None = None, **options) -> dict:
    """N03 から TopoJSON と記録（meta.json）を作る。返す値は記録の内容。"""
    opts = {**DEFAULTS, **{k: v for k, v in options.items() if v is not None}}
    out_dir = Path(out_dir or paths.SITE / "geo")
    out_dir.mkdir(parents=True, exist_ok=True)
    ms = mapshaper_cmd()
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        shp, inputs = find_shapefile(Path(src), tmp)
        name = name or shp.stem.lower().replace("-", "_")  # 例：n03_20260101
        attrs_csv = tmp / "attrs.csv"
        subprocess.run([*ms, "-i", str(shp), "encoding=utf8", "-o", str(attrs_csv), "format=csv"],
                       check=True, capture_output=True)
        lookup, check = build_lookup(
            _read_csv(attrs_csv),
            _read_csv(paths.REFERENCE / "koso_kuiki.csv"),
            _read_csv(paths.REFERENCE / "designated_cities.csv"),
        )
        lookup_csv = tmp / "lookup.csv"
        _write_csv(lookup_csv, lookup)
        topo_path = out_dir / f"{name}.topo.json"
        pref_names = json.dumps(codes.PREFECTURES, ensure_ascii=False)
        cmd = [
            *ms, "-i", str(shp), "encoding=utf8",
            "-filter", "!/000$/.test(N03_007)",  # 所属未定地を除く
            "-join", str(lookup_csv), "keys=N03_007,code", "string-fields=code,pref,city,koso,secondary",
            "-dissolve", "N03_007", "copy-fields=name,pref,city,city_name,koso,koso_name,secondary,secondary_name",
            "-rename-fields", "code=N03_007",
            "-filter-islands", f"min-area={opts['min_island_km2']}km2",
            "-simplify", "weighted", "keep-shapes", f"interval={opts['interval_m']}",
            "-rename-layers", "municipality_ward",
            "-dissolve", "city", "copy-fields=city_name,pref", "+", "name=municipality",
            "-dissolve", "secondary", "target=municipality_ward", "copy-fields=secondary_name,pref", "+",
            "name=secondary_medical_area",
            "-filter", 'secondary != ""', "target=secondary_medical_area",  # 北方領土の村は二次医療圏がない
            "-dissolve", "koso", "target=municipality_ward", "copy-fields=koso_name,pref", "+", "name=koso_kuiki",
            "-filter", 'koso != ""', "target=koso_kuiki",  # 北方領土の村は構想区域がない
            "-dissolve", "pref", "target=municipality_ward", "+", "name=prefecture",
            "-each", "code=city, name=city_name", "target=municipality",
            "-each", "code=secondary, name=secondary_name", "target=secondary_medical_area",
            "-each", "code=koso, name=koso_name", "target=koso_kuiki",
            "-each", f"code=pref, name=({pref_names})[pref]", "target=prefecture",
            "-filter-fields", "code,name,pref", "target=municipality,secondary_medical_area,koso_kuiki,prefecture",
            "-filter-fields", "code,name,pref,city,koso", "target=municipality_ward",
            "-o", str(topo_path), "format=topojson", "target=*", f"quantization={opts['quantization']}",
        ]
        r = subprocess.run(cmd, check=True, capture_output=True, text=True)
        version = subprocess.run([*ms, "-v"], check=True, capture_output=True, text=True).stdout.strip()
        files = [{"name": p.name, "bytes": p.stat().st_size, "sha256": manifest.sha256(p)} for p in inputs]

    topo = json.loads(topo_path.read_text(encoding="utf-8"))
    meta = {
        "format": "chiiki-od-geo/1",
        "name": name,
        "path": f"geo/{topo_path.name}",
        "generated_at": manifest.now(),
        "source": SOURCE,
        "attribution": ATTRIBUTION,
        "input_files": files,
        "tool": f"mapshaper {version}",
        "options": opts,
        "layers": summarize(topo),
        "bytes": topo_path.stat().st_size,
        "reference": {"koso_kuiki": "reference/koso_kuiki.csv", "designated_cities": "reference/designated_cities.csv"},
        "check": check,
        "notes": [
            "所属未定地（コードの末尾が000）は除いた。",
            f"面積{opts['min_island_km2']}km²未満の島は省略した。境界は約{opts['interval_m']}mより細かい凹凸を省いて簡略化した（地図の表示用。面積や距離の計算には使わない）。",
            "北方領土の6村は市区町村の層にはあるが、構想区域・二次医療圏がないため、その層にはない。",
            "構想区域・二次医療圏は reference/koso_kuiki.csv（令和7年度病床機能報告の構想区域マスタ）で市区町村（政令市は区）をまとめた。",
        ],
        # 手元のパスは公開リポジトリに残さない（ファイル名だけにする）
        "mapshaper_log": [re.sub(r"(?:[A-Za-z]:)?[\\/][^\s]*[\\/]", "", ln) for ln in (r.stderr or "").splitlines() if ln.strip()][-12:],
    }
    (out_dir / f"{name}.meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return meta


MERGE_JS = r"""
// 既存の TopoJSON の municipality_ward 層の地物を、対応表のコードごとに mergeArcs でまとめ、新しい層として加える。
// 弧（境界線）は既存のものをそのまま使うので、ほかの層の形は変わらない。
const fs = require("fs");
const { mergeArcs } = require("topojson-client");
const [topoPath, lookupPath, layer] = process.argv.slice(2);
const topo = JSON.parse(fs.readFileSync(topoPath, "utf8"));
const lookup = JSON.parse(fs.readFileSync(lookupPath, "utf8"));  // 区のコード → {code, name}
const groups = new Map();
for (const g of topo.objects.municipality_ward.geometries) {
  const t = lookup[g.properties.code];
  if (!t) continue;
  if (!groups.has(t.code)) groups.set(t.code, { name: t.name, pref: g.properties.pref, geoms: [] });
  groups.get(t.code).geoms.push(g);
}
const geometries = [...groups.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([code, x]) => {
  const m = mergeArcs(topo, x.geoms);
  return { type: m.type, arcs: m.arcs, properties: { code, name: x.name, pref: x.pref } };
});
// 層の順は LAYERS と同じにする（koso_kuiki の前に入れる）
const objects = {};
for (const [k, v] of Object.entries(topo.objects)) {
  if (k === "koso_kuiki") objects[layer] = { type: "GeometryCollection", geometries };
  if (k !== layer) objects[k] = v;
}
if (!objects[layer]) objects[layer] = { type: "GeometryCollection", geometries };
topo.objects = objects;
fs.writeFileSync(topoPath, JSON.stringify(topo));
"""


def add_secondary_layer(topo_path: Path | None = None, node_modules: str | Path | None = None) -> dict:
    """既存の TopoJSON（site/geo/）に二次医療圏の層を加え、meta.json を更新する。

    国土数値情報の元ファイルがなくても、市区町村（政令市は区）の層を reference/koso_kuiki.csv の
    二次医療圏でまとめて作れる。topojson-client（Node.js）の mergeArcs を使う。
    node_modules は topojson-client を入れたフォルダ（例：npm install --prefix <D> topojson-client@3 の <D>/node_modules）。
    """
    index = load_index()
    if not index and topo_path is None:
        raise FileNotFoundError("site/geo に地図の境界がありません")
    topo_path = Path(topo_path or paths.SITE / index[0]["path"])
    meta_path = topo_path.with_name(topo_path.name.replace(".topo.json", ".meta.json"))
    koso = _read_csv(paths.REFERENCE / "koso_kuiki.csv")
    lookup = {r["municipality_code5"]: {"code": r["secondary_area_code"], "name": r["secondary_area_name"]} for r in koso}
    node = shutil.which("node")
    if not node:
        raise RuntimeError("node が見つかりません")
    with tempfile.TemporaryDirectory() as td:
        js, lk = Path(td) / "merge.cjs", Path(td) / "lookup.json"
        js.write_text(MERGE_JS, encoding="utf-8")
        lk.write_text(json.dumps(lookup, ensure_ascii=False), encoding="utf-8")
        env = {**__import__("os").environ, "NODE_PATH": str(node_modules or "")}
        subprocess.run([node, str(js), str(topo_path), str(lk), "secondary_medical_area"], check=True, env=env,
                       capture_output=True, text=True)
    topo = json.loads(topo_path.read_text(encoding="utf-8"))
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["layers"] = summarize(topo)
    meta["bytes"] = topo_path.stat().st_size
    note = ("二次医療圏の層は、市区町村（政令市は区）の層を reference/koso_kuiki.csv の二次医療圏でまとめた"
            "（topojson-client の mergeArcs。境界線はほかの層と共有し、形は変えていない）。")
    meta["notes"] = [n for n in meta.get("notes", []) if not n.startswith("二次医療圏の層は")] + [note]
    meta["notes"] = [n.replace("構想区域がないため構想区域の層にはない", "構想区域・二次医療圏がないため、その層にはない")
                     for n in meta["notes"]]
    meta["secondary_layer_added_at"] = manifest.now()
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return meta


def load_index(site_dir: Path | None = None) -> list[dict]:
    """site/geo/*.meta.json の一覧（新しい時点が先）。catalog.json の geo 欄に入れる。"""
    d = Path(site_dir or paths.SITE) / "geo"
    out = []
    for p in sorted(d.glob("*.meta.json"), reverse=True):
        m = json.loads(p.read_text(encoding="utf-8"))
        entry = {k: m[k] for k in ("name", "path", "source", "attribution", "layers", "notes", "generated_at") if k in m}
        entry["unit_layers"] = UNIT_LAYERS
        entry["min_match"] = MIN_MATCH
        out.append(entry)
    return out


def layer_codes(site_dir: Path | None = None) -> dict[str, set[str]]:
    """いちばん新しい境界（site/geo/*.topo.json）の、層ごとの地域コード。境界がなければ空。"""
    index = load_index(site_dir)
    if not index:
        return {}
    topo = json.loads((Path(site_dir or paths.SITE) / index[0]["path"]).read_text(encoding="utf-8"))
    return {k: {g["properties"]["code"] for g in o["geometries"]} for k, o in topo["objects"].items()}


def map_coverage(unit: str, area_codes: list[str], layers: dict[str, set[str]]) -> dict:
    """結果の地域コードが地図の境界にどれだけあるか。サイトが地図を出すかどうかと同じ判定をする。

    返す値：{"layer": 使う層（なければ None）, "shown": 地図を出すか, "missing": 境界にないコード, "reason": 出さない理由}
    """
    allowed = UNIT_LAYERS.get(unit)
    name = UNIT_NAMES.get(unit, unit)
    if not allowed:
        return {"layer": None, "shown": False, "missing": [], "reason": f"集計単位（{name}）の地図の境界はまだありません"}
    codes_ = set(area_codes)
    best = max(allowed, key=lambda k: len(codes_ & layers.get(k, set())))
    missing = sorted(codes_ - layers.get(best, set()))
    shown = bool(codes_) and (len(codes_) - len(missing)) >= len(codes_) * MIN_MATCH
    reason = "" if shown else f"地域コードの{len(missing)}/{len(codes_)}件が地図の境界（{best}）にありません"
    return {"layer": best, "shown": shown, "missing": missing, "reason": reason}
