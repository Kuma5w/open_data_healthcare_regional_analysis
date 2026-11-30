"""いまの地図の境界（site/geo/*.topo.json）に、二次医療圏の層を加える。

国土数値情報の元ファイル（N03）がなくても、市区町村（政令市は区）の層を reference/koso_kuiki.csv の
二次医療圏でまとめて作れる（境界線はほかの層と共有し、形は変えない）。N03 から作り直すときは
scripts/make_boundaries.py が二次医療圏の層も作るので、これは要らない。

使い方:
    npm install --prefix /tmp/tj topojson-client@3
    python scripts/add_secondary_layer.py --node-modules /tmp/tj/node_modules
    chiiki-od catalog
"""

import argparse

from chiiki_od import boundaries


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--node-modules", required=True, help="topojson-client を入れた node_modules のフォルダ")
    a = ap.parse_args()
    meta = boundaries.add_secondary_layer(node_modules=a.node_modules)
    for k, v in meta["layers"].items():
        print(f"  {k}: {v['features']} 地物")


if __name__ == "__main__":
    main()
