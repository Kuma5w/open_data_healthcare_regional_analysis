"""コマンドライン: chiiki-od <サブコマンド>

  chiiki-od check                      データセット定義と指標カードを検証する
  chiiki-od list                       登録済みのデータセットと指標を一覧する
  chiiki-od fetch <dataset> [--from-dir D]  元データを取得する（data/raw/）
  chiiki-od convert <dataset>          Parquetに変換する（data/processed/）
  chiiki-od run <indicator> [--sample] [--unit U] [--small-area]  指標を計算する（data/outputs/。--small-area は町丁字ごと）
  chiiki-od results [indicator ...]    サイトに載せる結果を作る（site/results/）
  chiiki-od results --from-rows <id>   いまの結果の行から、要約・比べる相手・ファネルを作り直す
  chiiki-od compare <indicator> [--unit U] [--out F] [--wide]  比べる相手との差・比とファネルの位置をCSVに書く
                                                     （--wide：値の種類を横に並べ、地域ごとに1行）
  chiiki-od profile [id ...]           地域プロファイル（指標を1枚に並べたもの）を site/profiles/ に作る
  chiiki-od small-area-map [--pref NN ...] [--gpkg D] [--png]  町丁字の地図を site/small_area/ に作る
  chiiki-od transit-coverage [--pref NN ...]  駅・バス停の近くに住む割合を町丁字ごと（2025年）とメッシュごと（2040年）に data/processed/ に作る
                                       （--gpkg：元の精度の GeoPackage を D に。geopandas が要る）
  chiiki-od drive-time                 いちばん近い急性期の病院まで自動車でかかる時間を、500mメッシュごとに data/processed/ に作る
  chiiki-od catalog                    site/catalog.json を作る
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import catalog, compare, convert, fetch, profile, results, runner, small_area_map, specs


def _check(_args) -> int:
    res = specs.check_all()
    r2 = results.check()
    r3 = profile.check()
    res.errors += r2.errors + r3.errors + small_area_map.check()
    res.warnings += r2.warnings + r3.warnings
    for w in res.warnings:
        print(f"  注意: {w}")
    for e in res.errors:
        print(f"  エラー: {e}")
    print("OK" if res.ok else f"{len(res.errors)}件のエラー")
    return 0 if res.ok else 1


def _list(_args) -> int:
    print("データセット:")
    for p in specs.dataset_files():
        d = specs.load_dataset(p.stem)
        mark = "" if d["verified"] else "（未確認）"
        print(f"  {d['id']:<28} {d['title']}{mark}")
    print("指標:")
    for p in specs.card_files():
        c = specs.load_card(p.stem)
        mark = "" if specs.on_site(c) else "（サイトに出していない）"
        print(f"  {c['id']:<28} {c['name']}［{c['status']}］{mark}")
    return 0


def _run(args) -> int:
    card = specs.load_card(args.indicator)
    units = specs.units(card)
    # 初期表示の単位（output.units の先頭）は compute の既定値なので渡さない（出力ファイル名に単位を付けない）
    unit = args.unit if args.unit and args.unit != units[0] else None
    if args.unit and args.unit not in units:
        raise ValueError(f"{args.indicator} の集計単位は {', '.join(units)} です（--unit {args.unit} は使えません）")
    if args.small_area and (unit or args.ward_level):
        raise ValueError("--small-area は町丁字ごとの表を書き出すので、--unit・--ward-level と一緒には使えません")
    result, notes, out = runner.run(args.indicator, sample=args.sample, ward_level=args.ward_level, unit=unit,
                                    small_area=args.small_area)
    if args.sample:
        print("※ 合成サンプルデータでの実行です（実際の値ではありません）")
    print(result.head(20).to_string(index=False))
    for n in notes:
        print(f"注記: {n}")
    print(f"保存しました: {out}")
    return 0


def _results(args) -> int:
    ids = args.indicator or results.exportable()
    for cid in ids:
        if args.from_rows:
            out = results.rederive(cid, out_dir=args.out)
            print(f"行から作り直しました: {out}")
            continue
        out = results.export(cid, sample=args.sample, out_dir=args.out)
        print(f"保存しました: {out} と CSV（集計単位ごと）")
    if not args.sample:
        catalog.build()
        print("site/catalog.json を作り直しました")
    return 0


def _profile(args) -> int:
    ids = args.profile or [p.stem for p in profile.profile_files()]
    for pid in ids:
        out = profile.export(pid, out_dir=args.out)
        print(f"保存しました: {out} と CSV（集計単位ごと）")
    if not args.out:
        catalog.build()
        print("site/catalog.json を作り直しました")
    return 0


def _compare(args) -> int:
    import json

    doc = json.loads((results.results_dir() / f"{args.indicator}.json").read_text(encoding="utf-8"))
    unit = args.unit or doc["units"][0]
    if unit not in doc["views"]:
        raise ValueError(f"{args.indicator} には単位 {unit} がありません（{', '.join(doc['units'])}）")
    view = doc["views"][unit]
    if args.wide:
        if args.reference != "national" and not any(args.reference in (p.get("refs") or {}) for p in (view.get("compare") or {}).values()):
            raise ValueError(f"{args.indicator}（{unit}）には、比べる相手 {args.reference} がありません")
        table = compare.wide_table(view, args.reference)
    else:
        table = compare.long_table(view)
    if table.empty or not view.get("compare"):
        raise ValueError(f"{args.indicator}（{unit}）には、比べる相手との差・比がありません（比の値の種類がない、または医療機関の単位）")
    from . import paths

    out = Path(args.out) if args.out else paths.OUTPUTS / f"{args.indicator}.{unit}.{'wide' if args.wide else 'compare'}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(out, index=False, encoding="utf-8-sig", lineterminator="\n")
    print(f"保存しました: {out}（{len(table):,}行）")
    return 0


def _transit_coverage(args) -> int:
    from . import transit

    transit.build(args.pref)
    return 0


def _drive_time(_args) -> int:
    from . import drive_time

    drive_time.build()
    return 0


def _small_area_map(args) -> int:
    if args.png and not args.gpkg:
        raise ValueError("--png は --gpkg と一緒に使います")
    small_area_map.build(args.pref, site=not args.no_site, gpkg_dir=Path(args.gpkg) if args.gpkg else None, make_png=args.png)
    if not args.no_site:
        catalog.build()
        print("site/small_area/ と site/catalog.json を作りました")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="chiiki-od", description="地域医療構想オープンデータ共有基盤")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").set_defaults(func=_check)
    sub.add_parser("list").set_defaults(func=_list)
    f = sub.add_parser("fetch")
    f.add_argument("dataset")
    f.add_argument("--force", action="store_true", help="既にあるファイルも取り直す")
    f.add_argument("--from-dir", help="手元に保存した公表ファイル（公表元と同じファイル名）のフォルダから取り込む")
    f.set_defaults(func=lambda a: (fetch.fetch_dataset(a.dataset, force=a.force, from_dir=a.from_dir), 0)[1])
    c = sub.add_parser("convert")
    c.add_argument("dataset")
    c.set_defaults(func=lambda a: (convert.convert_dataset(a.dataset), 0)[1])
    r = sub.add_parser("run")
    r.add_argument("indicator")
    r.add_argument("--sample", action="store_true", help="tests/fixtures の合成サンプルで実行")
    r.add_argument("--ward-level", action="store_true", help="政令市を区単位のまま出力")
    r.add_argument("--unit", help="集計単位（指標カードの output.units のどれか。省略すると先頭）")
    r.add_argument("--small-area", action="store_true", help="町丁字ごとの表を書き出す（国勢調査の小地域集計を使う指標だけ。サイトには載せない）")
    r.set_defaults(func=_run)
    rs = sub.add_parser("results", help="サイトの「結果を見る」に載せる結果を site/results/ に作る")
    rs.add_argument("indicator", nargs="*", help="指標のid（省略すると output のある全指標）")
    rs.add_argument("--sample", action="store_true", help="合成サンプルで作る（--out が必要）")
    rs.add_argument("--out", help="書き出すフォルダ（既定は site/results）")
    rs.add_argument("--from-rows", action="store_true",
                    help="計算スクリプトを動かさず、いまの結果の行から要約・比べる相手・ファネルを作り直す（元データがないとき）")
    rs.set_defaults(func=_results)
    cp = sub.add_parser("compare", help="比べる相手（全国・同じ都道府県・同じ地域類型）との差・比と、ファネルの位置をCSVに書く")
    cp.add_argument("indicator")
    cp.add_argument("--unit", help="集計単位（省略すると初期表示の単位）")
    cp.add_argument("--out", help="書き出すCSV（既定は data/outputs/<id>.<単位>.compare.csv、--wide なら .wide.csv）")
    cp.add_argument("--wide", action="store_true", help="値の種類を横に並べた表（地域ごとに1行。値と、比べる相手との比）にする")
    cp.add_argument("--reference", default="national", choices=sorted(compare.REFS), help="--wide の比の比べる相手（既定は national）")
    cp.set_defaults(func=_compare)
    pf = sub.add_parser("profile", help="地域プロファイル（いまある指標の結果を、地域ごとに1枚に並べたもの）を site/profiles/ に作る")
    pf.add_argument("profile", nargs="*", help="プロファイルのid（省略するとすべて）")
    pf.add_argument("--out", help="書き出すフォルダ（既定は site/profiles）")
    pf.set_defaults(func=_profile)
    sm = sub.add_parser("small-area-map", help="町丁字の地図（令和7年の小地域集計を令和2年の小地域境界につないだもの）を site/small_area/ に作る")
    sm.add_argument("--pref", nargs="*", help="都道府県コード（省略すると47都道府県）")
    sm.add_argument("--gpkg", help="元の精度の GeoPackage（と match_summary.csv・unmatched_r7.csv）を書き出すフォルダ")
    sm.add_argument("--png", action="store_true", help="--gpkg のフォルダに確認用の画像も書く")
    sm.add_argument("--no-site", action="store_true", help="site/small_area/ を書かない（手元用だけ作る）")
    sm.set_defaults(func=_small_area_map)
    tc = sub.add_parser("transit-coverage", help="駅800m・バス停300m の範囲に住む人の割合を、令和7年の町丁字ごと（transit_coverage.parquet）と500mメッシュ × 市区町村ごとの2040年（transit_coverage_2040.parquet）に data/processed/ に作る")
    tc.add_argument("--pref", nargs="*", help="都道府県コード（省略すると47都道府県。指定するとその都道府県だけ作り直す）")
    tc.set_defaults(func=_transit_coverage)
    sub.add_parser("drive-time", help="いちばん近い急性期の病院（A、A・Bの目安）まで自動車でかかる時間を、500mメッシュごと（drive_time.parquet）に data/processed/ に作る"
                   ).set_defaults(func=_drive_time)
    sub.add_parser("catalog").set_defaults(
        func=lambda a: (catalog.build(), print("site/catalog.json を作りました"), 0)[2]
    )
    args = p.parse_args(argv)
    try:
        return args.func(args)
    except (FileNotFoundError, ValueError, NotImplementedError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
