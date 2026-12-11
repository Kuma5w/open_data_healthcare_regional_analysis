# 住民基本台帳に基づく人口（総務省）の使い方

総務省「住民基本台帳に基づく人口、人口動態及び世帯数」の【総計】年齢階級別人口（市区町村別）を Parquet にしたものです。

| データセットid | 時点 | 公表ファイル | 入手方法 |
|---|---|---|---|
| `population_jumin_r8` | 令和8年1月1日 | 000892953.xlsx | 総務省のページから直接取得できる |
| `population_jumin_r7` | 令和7年1月1日 | 2504ssnen.xlsx | e-Stat から手動でダウンロードし、`--from-dir` で取り込む |
| `population_jumin_r6`〜`_r3` | 令和6〜3年1月1日 | 2404ssnen.xlsx・2304ssnen.xlsx・2204ssnen.xlsx・2104ssnen.xlsx | 同じ（推移の指標で、各年の病床と同じ年の人口に使う） |
| `population_jumin_h30`・`_h27` | 平成30年・平成27年1月1日 | 1804ssnen.xls・1504ssnen.xls | 同じ（在宅医療の件数の推移で、2017年9月・2014年9月の件数の分母に使う） |

```bash
chiiki-od fetch population_jumin_r8
chiiki-od fetch population_jumin_r7 --from-dir ~/Downloads/population   # 2504ssnen.xlsx を置いたフォルダ
chiiki-od convert population_jumin_r7
for r in 3 4 5 6; do chiiki-od fetch population_jumin_r$r --from-dir ~/Downloads/population && chiiki-od convert population_jumin_r$r; done
for h in 27 30; do chiiki-od fetch population_jumin_h$h --from-dir ~/Downloads/population && chiiki-od convert population_jumin_h$h; done
```

令和3〜6年のファイルも、見出しと列の並びは令和7年と同じです。浜松市は2024年1月に7区を3区に再編したので、令和3〜5年のファイルには旧区（22131〜22137）が入っています。構想区域などにまとめるときは `areas.to_unit` が `reference/municipality_mergers.csv` でいまの区に読み替えます（市区町村の単位の `areas.municipality_population` も同じ）。

平成27・30年のファイル（`.xls`、令和2年まで同じ形）は形が少し違い、`jumin.py` が両方を読みます。

- 2行目だけが見出し（団体コード・都道府県名・市区町村名・性別・総数・0～4歳・5～9・…・100歳以上）。年齢は「歳」を付けない書き方です。
- 全国の行は団体コードが空で、都道府県名が「合計」です。
- 名前の末尾に「*」が付く行があります（読み取りで外します）。町村名は「松前郡松前町」のように郡名が付いています（令和3年以降のファイルと同じ）。
- 平成27年のファイルには富谷町（04423、2016年10月に市制施行）、平成27・30年のファイルには那珂川町（40305、2018年10月に市制施行）と浜松市の旧7区が、旧コードで入っています。どれも `reference/municipality_mergers.csv` でいまのコードに読み替えます。
- 平成27年1月1日の全国は128,226,483人、平成30年1月1日は127,707,259人で、どちらも市区町村と政令市の区の合計と一致しました。

## 列

| 列 | 内容 |
|---|---|
| `municipality_code` | 5桁（6桁の団体コードから検査数字を除いたもの）。全国は `00000` |
| `pref_name`・`municipality_name` | 都道府県名・市区町村名 |
| `sex` | `total`（男女計）・`male`・`female` |
| `level` | 行の種類（下表） |
| `pop_total` | 総数 |
| `age_00_04` 〜 `age_95_99`・`age_100plus` | 5歳階級 |
| `pop_0_14`・`pop_15_64`・`pop_65plus`・`pop_75plus` | 5歳階級を足したもの |
| `age_sum_gap` | 総数と5歳階級の合計の差（下の注意を参照） |
| `as_of` | 時点 |

## 行の種類（level）と二重計上

1つの表に、市区町村の行と集計行が混ざっています。

| level | 内容 | 足し上げに使うか |
|---|---|---|
| `municipality` | 市町村（東京都の特別区を含む） | 使う |
| `ward` | 政令指定都市の区 | 使う |
| `designated_city` | 政令指定都市の合計 | 使わない（区と二重） |
| `county` | 郡の合計 | 使わない（町村と二重） |
| `islands` | 東京都の島しょの合計 | 使わない（町村と二重） |
| `prefecture`・`national` | 都道府県・全国 | 使わない |

`municipality` と `ward` の行を足すと、全国の総数と一致します（令和3〜8年で確認）。構想区域にまとめるときは `chiiki_od.areas.population_units` と `to_koso` を使います（`reference/koso_kuiki.csv` は政令市を区単位で持っています）。

## 注意

- 外国人住民が少ない市区町村では、外国人住民の5歳階級の内訳が非公表です。そのため総数と5歳階級の合計が合わない行があり、`pop_65plus` などはわずかに少なく数えられます（差は `age_sum_gap`）。
- 外国人住民のうち性別欄が空欄の人は男女に計上されず、総数にのみ計上されます。`male`＋`female` は `total` と一致しない場合があります。
- 北方領土の6村は人口0で、構想区域の対応表にはありません。

確認用の全国の値：

| 時点 | 総数 | 65歳以上 | 75歳以上 |
|---|---:|---:|---:|
| 令和3年1月1日 | 126,654,244 | 35,768,503 | 18,332,800 |
| 令和4年1月1日 | 125,927,902 | 35,929,389 | 18,554,599 |
| 令和5年1月1日 | 125,416,877 | 35,888,947 | 19,264,480 |
| 令和6年1月1日 | 124,885,175 | 35,925,760 | 19,976,273 |
| 令和7年1月1日 | 124,330,690 | 35,916,427 | 20,664,082 |

出典表記の例：出典：総務省「住民基本台帳に基づく人口、人口動態及び世帯数」（令和7年1月1日現在）を加工して作成
