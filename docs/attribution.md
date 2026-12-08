# 出典表記

このリポジトリは元データを含みません。各データの取得元と利用規約は `datasets/<id>.yaml` の `source_page` と `license` に書いてあります。成果物（表・図・論文・スライド）には、そこに書いた出典表記を付けてください。`chiiki-od run` が出力する実行記録（`data/outputs/<指標>.json`）の `attribution` と、サイトの「結果を見る」の「計算の記録と出典」（印刷にも入ります）にも同じ文が入ります。

## 厚生労働省のデータ

厚生労働省ホームページの利用規約（https://www.mhlw.go.jp/chosakuken/index.html）に従います。

- 出典を記載する。
- 編集・加工して利用する場合は、出典とは別に、編集・加工したことを記載する。
- 加工した情報を、国が作成したかのような形で公表・利用しない。

記載例：

> 出典：厚生労働省「令和7年度病床機能報告公表データ」（https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/open_data_00020.html）を加工して作成

### 介護サービス情報公表システムのオープンデータ

上に加えて、介護サービス情報公表システムから抽出したデータであることを表示します。また、厚生労働省は利用状況を把握するため、データを利用した場合にフォームから連絡するよう依頼しています（https://www.mhlw.go.jp/stf/kaigo-kouhyou_opendata.html）。

## 総務省のデータ

住民基本台帳に基づく人口などは、総務省の利用規約に従います（URLは `datasets/population_jumin_r7.yaml`・`population_jumin_r8.yaml` に記載。要確認）。

## e-Stat で公表されている統計（患者調査・介護給付費等実態統計・統計でみる市区町村のすがた・国勢調査）

政府統計の総合窓口（e-Stat）の利用規約（https://www.e-stat.go.jp/terms-of-use）に従います。出典の書き方は `datasets/patient_survey_r5_rates.yaml`・`ltc_recipients_r8.yaml`・`municipal_base_2026.yaml`・`census_r7_small_area_age.yaml`・`census_r7_small_area_households.yaml` の `license.attribution` にあります。

> 出典：総務省統計局「令和7年国勢調査 小地域集計」（第6-1表）を加工して作成

## 国立社会保障・人口問題研究所のデータ

日本の地域別将来推計人口（令和5年推計）は、研究所のホームページのコンテンツの利用条件（https://www.ipss.go.jp/site-ad/link/anlink.html）に従います。出典を記載し、編集・加工したときはその旨を別に記載します。

> 出典：国立社会保障・人口問題研究所「日本の地域別将来推計人口（令和5年推計）」（https://www.ipss.go.jp/pp-shicyoson/j/shicyoson23/t-page.asp）を加工して作成

## 国土交通省のデータ（地図の境界）

サイトの地図の境界は、国土数値情報（行政区域データ、令和8年1月1日時点）から作っています（`site/geo/`、作り方は `reference/README.md`）。使用許諾条件は「オープンデータ（CC BY 4.0）」です（2026-11-26 に公表ページで確認）。

記載例：

> 出典：国土交通省「国土数値情報（行政区域データ）」（令和8年1月1日時点）を加工して作成

境界は表示用に簡略化しているため、面積や距離の計算には使わないでください。原典は国土地理院「数値地図（国土基本情報）」などです（公表ページの原典表示：測量法に基づく国土地理院長承認（複製）R 7JHf 351）。
