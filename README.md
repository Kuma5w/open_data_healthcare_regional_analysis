# 地域医療構想 オープンデータ共有基盤

地域医療構想の分析に携わる研究者どうしで、オープンデータを使った**基本的な分析の考え方と方法を共有する**ためのリポジトリです。

データや生成AIへの慣れは人によって違います。そこで、指標ごとに「作成者がどんな意図でその指標を作ったのか」を**指標カード**に書き残し、計算はスクリプトで再現できるようにしています。サイトに置く解説チャットボットは、この指標カードを根拠に質問に答えます。

サイト：https://kuma5w.github.io/open_data_healthcare_regional_analysis/

> 状態（2026年12月）：データセット57、指標73（構想区域版を単位の切り替えにまとめた。2026-11-30）。指標はすべて草案（`status: draft`）で、意見をもらいながら直していく段階です。サイトの「結果を見る」から地域を選んで、表・グラフ・地図・CSV・印刷用の1枚を出せます。表示の切り替えは、質問窓口に「熊本県の結果を出して」と書いてもできます。

## はじめての方へ

インストールしなくても、サイトだけで使えます。

1. **サイトで指標を選ぶ**：[指標の一覧](https://kuma5w.github.io/open_data_healthcare_regional_analysis/)から、関心のある指標を開きます。
2. **指標カードを読む**：作成者の意図、分子と分母、なぜその分母を選んだか、注意点が書いてあります。数値より先に、ここを読んでください。
3. **結果を見る**：地域を選ぶと、表・グラフ・地図が出ます。指標によっては、単位（市区町村・二次医療圏・構想区域・都道府県・医療機関）と値の種類（人口あたり・実数・年齢調整・2040年の需要あたり・可住地面積あたり）を切り替えたり、同じ地域類型（大都市型・地方都市型・人口の少ない地域）の中で比べたりできます。CSV をダウンロードしたり、印刷用の1枚を出したりできます。
4. **質問窓口に聞く**：指標の意味を、カードを根拠にAIが答えます。AIの接続先は各自で設定します（[docs/site.md](docs/site.md) の「質問窓口の接続先」）。「熊本県の結果を出して」のような表示の切り替えは、AIを設定しなくても使えます。
5. **地域プロファイルを見る**：1つの地域（市区町村・二次医療圏・構想区域・都道府県）について、いまある指標を5つのブロックに並べた1枚です。まだ指標がない項目は「これから作る指標」として、必要なデータと一緒に並べています（[定義](profiles/region_profile.yaml)、[docs/site.md](docs/site.md) の「地域プロファイル」）。
6. **町丁字の地図を見る**：令和7年国勢調査の小地域集計から、高齢化率や一人暮らしの高齢者の割合を町丁字ごとに色分けした地図です（令和2年の小地域境界に当てています）。地区にマウスを当てると人数も出ます。図は PNG・SVG で、値は CSV で保存できます（[docs/site.md](docs/site.md) の「町丁字の地図」）。
7. **手元で再現する**：計算はすべてスクリプトで再現できます（下の「はじめかた」）。

### 感想・意見を送る

使ってみた感想、分かりにくかった点、指標の考え方への意見を歓迎します。[Issue の「使ってみた感想・意見」](https://github.com/Kuma5w/open_data_healthcare_regional_analysis/issues/new?template=feedback.md)から送ってください。Issue は公開されます。新しい指標の提案は「新しい指標の相談」のテンプレートを使ってください。

## 指標の一覧

| 分野 | 指標 | 単位 | 使うデータ |
|---|---|---|---|
| 人口・世帯 | [2040年の推計人口と増減](indicators/population_projection_2040.yaml)（2025年＝1。総人口・15〜64歳・65歳以上・75歳以上・85歳以上。構想区域・二次医療圏では急性期拠点機能の目安：2040年の人口 ÷ 30万人・÷ 20万人） | 構想区域・二次医療圏・市区町村・都道府県 | 社人研 地域別将来推計人口（令和5年推計）、令和7年国勢調査 小地域集計（浜通り地域の按分） |
| 人口・世帯 | [85歳以上人口の割合](indicators/pop_85plus_share.yaml) | 市区町村・二次医療圏・構想区域・都道府県 | 住民基本台帳人口（令和8年） |
| 人口・世帯 | [一人暮らしの高齢者の割合](indicators/elderly_living_alone_share.yaml)（65歳以上人口に占める65歳以上の単独世帯。町丁字ごとの値は手元で書き出せる） | 市区町村・二次医療圏・構想区域・都道府県 | 令和7年国勢調査 小地域集計 |
| 人口・世帯 | [高齢者だけの世帯の割合](indicators/elderly_only_household_share.yaml)（一般世帯に占める65歳以上の世帯員だけの世帯） | 市区町村・二次医療圏・構想区域・都道府県 | 令和7年国勢調査 小地域集計 |
| 人口・世帯 | [65歳以上の単独世帯の割合](indicators/elderly_single_household_share.yaml)（一般世帯に占める一人暮らしの高齢者の世帯） | 市区町村・二次医療圏・構想区域・都道府県 | 令和7年国勢調査 小地域集計 |
| 人口・世帯 | [高齢夫婦のみの世帯の割合](indicators/elderly_couple_household_share.yaml)（一般世帯に占める夫65歳以上・妻60歳以上の夫婦のみの世帯） | 市区町村・二次医療圏・構想区域・都道府県 | 令和7年国勢調査 小地域集計 |
| 医療機関・病床 | [回復期病床の割合](indicators/recovery_bed_share.yaml) | 構想区域・二次医療圏・市区町村・都道府県・医療機関 | 病床機能報告（令和7年度） |
| 医療機関・病床 | [回復期病床の割合の推移](indicators/recovery_bed_share_trend.yaml)（2021〜2025年。分子・分母・割合の3本線） | 構想区域・二次医療圏・市区町村・都道府県 | 病床機能報告（令和3〜7年度） |
| 医療機関・病床 | [75歳以上人口10万人あたり回復期病床数の推移](indicators/recovery_beds_per_100k_75plus_trend.yaml)（2021〜2025年。分子・分母・値の3本線） | 構想区域・二次医療圏・市区町村・都道府県 | 病床機能報告（令和3〜7年度）、住民基本台帳人口（令和3〜7年） |
| 医療機関・病床 | [75歳以上人口10万人あたり回復期病床数](indicators/recovery_beds_per_100k_75plus.yaml) | 構想区域・二次医療圏・市区町村・都道府県 | 病床機能報告（令和7年度）、住民基本台帳人口 |
| 医療機関・病床 | [人口10万人あたり高度急性期・急性期の病床数](indicators/acute_beds_per_100k.yaml) | 構想区域・二次医療圏・市区町村・都道府県 | 病床機能報告（令和7年度）、住民基本台帳人口 |
| 医療機関・病床 | [病床稼働率](indicators/bed_occupancy.yaml)（高度急性期・急性期。機能区分別の値も列に。在棟患者延べ数 ÷（許可病床数 × 365日）） | 構想区域・二次医療圏・市区町村・都道府県・医療機関 | 病床機能報告（令和7年度、令和6年度の実績） |
| 医療機関・病床 | [75歳以上人口10万人あたり慢性期の病床数](indicators/chronic_beds_per_100k_75plus.yaml)・[療養病床数](indicators/ltc_beds_per_100k_75plus.yaml)（療養病床は病院と一般診療所） | 構想区域・二次医療圏・市区町村・都道府県 | 病床機能報告（令和7年度）、医療施設調査（令和7年）、住民基本台帳人口 |
| 医療機関・病床 | 人口10万人あたりの[病院数](indicators/hospitals_per_100k.yaml)・[一般診療所数](indicators/general_clinics_per_100k.yaml)・[歯科診療所数](indicators/dental_clinics_per_100k.yaml) | 市区町村・二次医療圏・構想区域・都道府県 | 医療施設調査（令和7年）、住民基本台帳人口 |
| 救急・手術・入院 | 人口10万人あたりの[救急車の受入件数](indicators/ambulance_per_100k.yaml)・[全身麻酔の手術件数](indicators/ga_surgeries_per_100k.yaml)・[夜間・休日に受診した患者延べ数](indicators/night_holiday_visits_per_100k.yaml)（病院だけ。区域の中での集まり方、医療機関ごとの件数・区域の中の順位と割合、急性期病院A・B基準（実績）の目安も） | 構想区域・二次医療圏・市区町村・都道府県・医療機関 | 病床機能報告（令和7年度、令和6年度の実績）、住民基本台帳人口（令和7年） |
| 救急・手術・入院 | [緊急手術の件数の目安](indicators/emergency_surgeries_per_100k.yaml)（手術の休日・時間外・深夜加算の算定件数、人口10万人あたり。病院だけ。区域の中での集まり方、医療機関ごとの件数・区域の中の順位と割合も） | 構想区域・二次医療圏・市区町村・都道府県・医療機関 | 病床機能報告（令和7年度、令和6年度の実績）、住民基本台帳人口（令和7年） |
| 救急・手術・入院 | [DPC退院患者数](indicators/dpc_discharges_per_100k.yaml)（DPC「退院患者調査」の分析対象、人口10万人あたり。提出月数が12に満たない病院は年換算、合併した病院は合算。手術ありの割合、令和5年度からの増減（同じ病院どうし）、医療機関ごとの MDC別の件数・区域の中の順位と割合も） | 構想区域・二次医療圏・市区町村・都道府県・医療機関 | DPC「退院患者調査」の結果報告（令和6年度・令和5年度）、住民基本台帳人口（令和7年） |
| 救急・手術・入院 | [入院患者の流出率](indicators/inpatient_outflow_rate.yaml)・[流入率](indicators/inpatient_inflow_rate.yaml)（機能区分ごとの率と最大の流出先・流入元、患者調査の推計流出・流入患者割合も） | 構想区域 | 地域医療構想の見える化（令和7年度。NDB 2024年度、患者調査 2023年） |
| 医師・歯科医師・薬剤師 | [医療施設従事医師数](indicators/physicians_per_100k.yaml)（人口10万人あたり。病院・診療所の内訳と、主たる診療科45区分の人数も）、主な診療科：[内科系](indicators/internal_medicine_physicians_per_100k.yaml)・[外科系](indicators/surgical_physicians_per_100k.yaml)・[救急科](indicators/emergency_physicians_per_100k.yaml)・[麻酔科](indicators/anesthesiologists_per_100k.yaml)（人口10万人あたり）、[小児科](indicators/pediatricians_per_100k_under15.yaml)（15歳未満人口10万人あたり）、[産婦人科・産科・婦人科](indicators/obgyn_physicians_per_100k_women15_49.yaml)（15〜49歳女性人口10万人あたり） | 構想区域・二次医療圏・市区町村・都道府県 | 令和6年医師・歯科医師・薬剤師統計（主たる従業地、2024年12月31日）、住民基本台帳人口（令和7年） |
| 医師・歯科医師・薬剤師 | 人口10万人あたりの[医療施設従事歯科医師数](indicators/dentists_per_100k.yaml)（[病院](indicators/hospital_dentists_per_100k.yaml)・[診療所](indicators/clinic_dentists_per_100k.yaml)も）、[薬局・医療施設従事薬剤師数](indicators/pharmacists_per_100k.yaml)（[薬局](indicators/pharmacy_pharmacists_per_100k.yaml)・[病院](indicators/hospital_pharmacists_per_100k.yaml)も） | 構想区域・二次医療圏・市区町村・都道府県 | 令和6年医師・歯科医師・薬剤師統計（主たる従業地、2024年12月31日）、住民基本台帳人口（令和7年） |
| 医療へのアクセス | [急性期の病院（Aの目安）まで自動車で60分以内に住む人口の割合](indicators/drive_60min_acute_a_pop_share.yaml)・[急性期の病院（A・Bの目安）まで自動車で30分以内に住む人口の割合](indicators/drive_30min_acute_ab_pop_share.yaml)（いちばん近い病院までの時間だけを、病院の側から1回の探索でまとめて求めたもの。65歳以上と2040年の人口での割合も） | 構想区域・二次医療圏・市区町村・都道府県 | 国土数値情報 道路（2024年9月）・高速道路・500mメッシュ別将来推計人口、医療情報ネット、病床機能報告（令和7年度）、令和3年度 全国道路・街路交通情勢調査、令和7年国勢調査、社人研 地域別将来推計人口 |
| 医療へのアクセス | [駅・バス停の近くに住む人口の割合](indicators/near_transit_pop_share.yaml)（駅800m・バス停300m 以内。運行本数は考えない基準の版。65歳以上の割合も） | 市区町村・二次医療圏・構想区域・都道府県 | 国土数値情報 鉄道（2025年度）・バス停留所（2022年度）・500mメッシュ別将来推計人口（2020年の人口）、令和2年国勢調査 基本単位区、令和7年国勢調査 小地域集計 |
| 医療へのアクセス | [通勤・通学に自家用車を使う人の割合](indicators/car_commute_share.yaml)（15歳以上、常住地。利用交通手段「不詳」を除く。鉄道・乗合バス・自転車・徒歩のみの割合も） | 構想区域・二次医療圏・市区町村・都道府県 | 令和2年国勢調査 従業地・通学地による人口・就業状態等集計 第18表 |
| 医療へのアクセス | [2040年の人口で見た、駅・バス停の近くに住む人口の割合](indicators/near_transit_pop_share_2040.yaml)（いまの駅・バス停が残るとしたとき。65歳以上・75歳以上の割合と、同じ方法の2020年の割合も） | 市区町村・二次医療圏・構想区域・都道府県 | 国土数値情報 500mメッシュ別将来推計人口（令和6年国政局推計）・鉄道・バス停留所、令和2年国勢調査 基本単位区、社人研 地域別将来推計人口 |
| 在宅医療 | [在宅療養支援診療所・病院の数](indicators/homecare_support_per_100k_75plus.yaml)（75歳以上人口10万人あたり。機能強化型と在宅療養後方支援病院の数も） | 構想区域・二次医療圏・市区町村・都道府県 | 地方厚生局 届出受理医療機関名簿（令和8年10・11月）、住民基本台帳人口（令和8年） |
| 在宅医療 | 75歳以上人口10万人あたりの[訪問診療](indicators/home_visits_per_100k_75plus.yaml)・[往診](indicators/house_calls_per_100k_75plus.yaml)・[在宅での看取り](indicators/home_end_of_life_care_per_100k_75plus.yaml)・[歯科訪問診療](indicators/home_dental_visits_per_100k_75plus.yaml)の件数（2023年9月の1か月。医療機関の所在地で数えたもの。病院・診療所、在宅療養支援病院・診療所とそれ以外、居宅・施設の内訳と、実施した施設の数も） | 構想区域・二次医療圏・市区町村・都道府県 | 在宅医療にかかる地域別データ集（令和5年のシート。医療施設調査の特別集計）、住民基本台帳人口（令和6年） |
| 在宅医療 | 訪問診療・往診・在宅での看取り・歯科訪問診療の件数の推移（[訪問診療](indicators/home_visits_per_100k_75plus_trend.yaml)・[往診](indicators/house_calls_per_100k_75plus_trend.yaml)・[看取り](indicators/home_end_of_life_care_per_100k_75plus_trend.yaml)・[歯科](indicators/home_dental_visits_per_100k_75plus_trend.yaml)。2014・2017・2020・2023年の各9月の1か月、75歳以上人口10万人あたり。分子・分母・値の3本線） | 構想区域・二次医療圏・市区町村・都道府県 | 在宅医療にかかる地域別データ集（平成26・29年、令和2・5年のシート）、住民基本台帳人口（平成27・30年、令和3・6年） |
| 在宅医療 | [居宅等で調剤できる薬局の数](indicators/home_pharmacies_per_100k_75plus.yaml)（75歳以上人口10万人あたり。薬局の総数、24時間対応・地域輪番制、地域連携薬局の数も） | 構想区域・二次医療圏・市区町村・都道府県 | 在宅医療にかかる地域別データ集（令和6年のシート、2024年12月）、住民基本台帳人口（令和7年） |
| 介護 | 65歳以上人口1万人あたり事業所数：[訪問介護](indicators/homecare_offices_per_65plus.yaml)・[訪問看護](indicators/visiting_nursing_offices_per_65plus.yaml)・[訪問リハビリテーション](indicators/visiting_rehab_offices_per_65plus.yaml)・[通所介護](indicators/day_service_offices_per_65plus.yaml)・[通所リハビリテーション](indicators/day_rehab_offices_per_65plus.yaml)・[短期入所生活介護](indicators/short_stay_offices_per_65plus.yaml) | 市区町村・二次医療圏・構想区域・都道府県 | 介護サービス情報公表システム、住民基本台帳人口 |
| 介護 | [介護保険施設の定員](indicators/ltc_facility_capacity_per_100k_75plus.yaml)（75歳以上人口10万人あたり。介護老人保健施設・介護老人福祉施設・介護医療院の内訳も。地域密着型介護老人福祉施設は入らない） | 構想区域・二次医療圏・市区町村・都道府県 | 在宅医療にかかる地域別データ集（令和6年のシート。介護サービス施設・事業所調査、2024年10月1日）、住民基本台帳人口（令和7年） |
| 精神科医療 | 人口10万人あたりの[精神病床数](indicators/psychiatric_beds_per_100k_pref.yaml)・[在院患者数](indicators/psychiatric_inpatients_per_100k_pref.yaml)・[精神科医師数](indicators/psychiatrists_per_100k_pref.yaml)、[精神病床の利用率](indicators/psychiatric_bed_occupancy_pref.yaml)、[措置入院受入可能病床の利用状況](indicators/involuntary_bed_use_pref.yaml) | 都道府県 | 精神保健福祉資料（630調査、令和7年度）、住民基本台帳人口 |
| 精神科医療 | [人口10万人あたり精神病床数（医療施設調査）](indicators/psychiatric_beds_per_100k.yaml) | 構想区域・二次医療圏・市区町村・都道府県 | 医療施設調査（令和7年）、住民基本台帳人口 |
| 精神科医療 | [精神科救急医療体制整備事業に参画する病院数](indicators/psy_emergency_hospitals_per_1m_pref.yaml)、専門外来を持つ病院数：[児童・思春期](indicators/child_adolescent_clinics_per_1m_pref.yaml)・[依存症](indicators/addiction_clinics_per_1m_pref.yaml)・[認知症](indicators/dementia_clinics_per_1m_pref.yaml)・[うつ病](indicators/depression_clinics_per_1m_pref.yaml)・[発達障害](indicators/developmental_clinics_per_1m_pref.yaml)・[摂食障害](indicators/eating_disorder_clinics_per_1m_pref.yaml)、[医療保護入院の1年時点の退院率](indicators/medical_protection_discharge_1y_pref.yaml) | 都道府県 | 精神保健福祉資料（630調査、令和7年度）、住民基本台帳人口 |

人口あたりの指標の分母（総人口・65歳以上・75歳以上・20歳未満など）と、その理由は各カードに書いてあります。二次医療圏・構想区域などに切り替えられる指標のうち11指標は、年齢調整（患者調査の受療率・介護の受給率による）・2040年の需要あたり（社人研の地域別将来推計人口による）・可住地面積あたりの値も見られます（[docs/datasets/demand_adjustment.md](docs/datasets/demand_adjustment.md)）。`chiiki-od list` でも一覧できます。単位を切り替えられる指標は、以前は構想区域版を別の指標にしていたものを1つにまとめました（古いリンクはまとめた指標に読み替えます）。二次医療圏と構想区域は、秋田県と三重県のほかは同じ区切りです。

## 3つの約束

1. **数値はスクリプトが作る。** AIや手作業で数値を作らない。チャットボットやボタン出力も、登録済みの指標スクリプトを呼ぶだけにする。
2. **指標には必ずカードを付ける。** 意図・分子と分母・なぜその分母か・注意点を書く。カードのない指標は共有しない。
3. **出典と加工を明記する。** 元データの取得元・時点・ハッシュ値を記録し、成果物には出典と「加工して作成」を書く。

## 構成

```
datasets/        データセット定義（取得元URL・時点・列名の対応・利用規約）
indicators/      指標カード（<id>.yaml）と計算スクリプト（<id>.py）を1対1で置く。分野の表（_themes.yaml）も
profiles/        地域プロファイルの定義（どの指標のどの値を、どのブロックに並べるか。まだない項目の一覧）
reference/       共通対応表（政令市、構想区域、二次医療圏、市町村合併）
codebooks/       変換後の列名と元の見出し・必須区分・欠損の件数の対応表
src/chiiki_od/   共通部品（市区町村コード、変換、実行、検証）
schemas/         指標カードとデータセット定義の形式（JSON Schema）
manifests/       取得・変換の記録（どのURLのどのファイルから作ったか）
site/            指標カタログのサイトと質問窓口（index.html と、catalog・results・profile・small-area-map コマンドで作る JSON・CSV、geo/ に地図の境界、small_area/ に町丁字の地図）
docs/            指標カードの書き方、変換の決まり、出典表記、データセットごとの使い方（docs/datasets/）
scripts/         対応表を作り直すスクリプトなど
tests/           テストと合成サンプルデータ
data/            元データ・変換後データ・計算結果（Gitには入れない）
```

## はじめかた

Python 3.10以上が必要です。

```bash
git clone https://github.com/Kuma5w/open_data_healthcare_regional_analysis.git
cd open_data_healthcare_regional_analysis
pip install -e ".[dev]"          # uv を使う場合は uv sync --extra dev

chiiki-od check                  # データセット定義と指標カードの検証
chiiki-od list                   # 登録済みのデータセットと指標
chiiki-od run homecare_offices_per_65plus --sample   # 合成サンプルで見本指標を計算
```

### 実データで計算する

```bash
chiiki-od fetch kaigo_jigyosho_110      # 元データを data/raw/ に取得
chiiki-od convert kaigo_jigyosho_110    # data/processed/ に Parquet で保存
chiiki-od run homecare_offices_per_65plus
```

訪問介護の指標には、人口データ（`population_jumin_r8`）の取り込みも必要です。

サイトの「結果を見る」に載せる結果は、`chiiki-od results` で `site/results/` に作ります（[docs/site.md](docs/site.md)）。地域プロファイル（指標を地域ごとに1枚に並べたもの）は、`chiiki-od profile` で `site/profiles/` に作ります（元データがなくても、公開している結果から作れます）。町丁字の地図は、`chiiki-od small-area-map` で `site/small_area/` に作ります（国勢調査の小地域集計と境界データが要る。geopandas を使うので `pip install -e ".[geo]"`）。駅・バス停の近くに住む人の割合は、`chiiki-od transit-coverage` で `data/processed/` に町丁字ごと（2025年）と500mメッシュ × 市区町村ごと（2040年）の表を作ってから、`chiiki-od results near_transit_pop_share near_transit_pop_share_2040` を実行します（[docs/datasets/transit_access.md](docs/datasets/transit_access.md)）。急性期の病院まで自動車でかかる時間は、`chiiki-od drive-time` で `data/processed/` に500mメッシュごとの表を作ってから、`chiiki-od results drive_60min_acute_a_pop_share drive_30min_acute_ab_pop_share` を実行します（[docs/datasets/drive_time.md](docs/datasets/drive_time.md)。全国で2分ほど）。比べる相手（全国・同じ都道府県・同じ地域類型）との差・比とファネルプロットの位置は、`chiiki-od compare <指標> --unit <単位>` で縦長のCSVに、`--wide` を付けると値の種類を横に並べたCSV（地域ごとに1行）に書き出せます（元データがなくても、公開している結果から作れます）。

### 手元に保存した公表ファイルから取り込む

公表元のファイル名のまま保存したフォルダを指定すると、ダウンロードせずに取り込めます（記録には公表元のURLとハッシュ値が残ります）。

```bash
chiiki-od fetch bed_function_report_r7_form2_monthly --from-dir ~/Downloads/R7_hosp
chiiki-od convert bed_function_report_r7_form2_monthly
```

変換の決まり（全列を文字列で読む、記号は0にせず欠損にする、市区町村コードは5桁で比べる、など）と、手作業でダウンロードするデータの一覧は、[docs/data_conversion.md](docs/data_conversion.md) にまとめてあります。

データセットごとの使い方と注意点は docs/datasets/ にあります。

- [病床機能報告](docs/datasets/bed_function_report.md)（令和3〜7年度。過年度の注意点は末尾）
- [外来機能報告](docs/datasets/outpatient_function_report.md)
- [地方厚生局の届出受理医療機関名簿](docs/datasets/kouseikyoku_todokede.md)
- [DPC「退院患者調査」の結果報告](docs/datasets/dpc_discharge.md)（医療機関別の表。年度のつなぎ方・年換算・合併の扱い）
- [介護サービス事業所](docs/datasets/kaigo_jigyosho.md)
- [医療施設調査](docs/datasets/medical_facility_survey.md)
- [精神保健福祉資料（630調査）](docs/datasets/mental_health_630.md)
- [住民基本台帳人口](docs/datasets/population_jumin.md)
- [令和7年国勢調査 小地域集計](docs/datasets/census_small_area.md)（町丁・字等。年齢別人口と世帯の家族類型）と、令和2年国勢調査の小地域境界（町丁字の地図に使う）
- [駅・バス停の近接人口に使うデータ](docs/datasets/transit_access.md)（国土数値情報の鉄道・バス停留所・500mメッシュ別将来推計人口、令和2年国勢調査の基本単位区）
- [急性期の病院まで自動車でかかる時間に使うデータ](docs/datasets/drive_time.md)（国土数値情報の道路・高速道路、医療情報ネット、全国道路・街路交通情勢調査）
- [年齢調整・2040年の需要・可住地面積に使うデータ](docs/datasets/demand_adjustment.md)（患者調査・介護給付費等実態統計・地域別将来推計人口・統計でみる市区町村のすがた）

### 変換後のデータを直接使う

Parquet は pandas・R・DuckDB のどれからでも読めます。

```python
import duckdb
duckdb.sql("""
  SELECT pref_name, count(*) AS n
  FROM 'data/processed/kaigo_jigyosho_110.parquet'
  GROUP BY 1 ORDER BY 2 DESC
""")
```

```r
library(arrow)
df <- read_parquet("data/processed/kaigo_jigyosho_110.parquet")
```

## 指標を追加する

[CONTRIBUTING.md](CONTRIBUTING.md) を見てください。流れは、Issueで相談 → `indicators/_template.yaml` からカードを書く → 計算スクリプトを書く → `chiiki-od check` と `pytest` → プルリクエスト → レビュー、です。カードの書き方は [docs/indicator_card_guide.md](docs/indicator_card_guide.md) にあります。

新しいデータセットを足すときは、`datasets/_template.yaml` から定義を書きます。手順と決まりは [docs/data_conversion.md](docs/data_conversion.md) にあります。

## 作業の進め方

1. 雛形：構成・指標カードの型・共通対応表（済）
2. データの変換と指標（済。いまの数はこのページの冒頭）
3. 指標カタログのサイトと解説チャットボット（済。[docs/site.md](docs/site.md)）
4. ボタン出力：表・グラフ・CSV・印刷・再現の手順、塗り分け地図、質問窓口からの地域の指定、推移のグラフ（済）
5. 公開して、プルリクエストの受け付けを始める（公開済み。少数の研究者に試してもらい、感想をもとに直している ← いま）

## 免責事項

このリポジトリとサイトは、地域医療の分析に携わる研究者どうしの情報交換を目的として、厚生労働省などの国の機関が公開しているデータを、研究者が独自に集計・加工したものです。

- **公式の情報ではありません。** 国、自治体、医療機関などの公式な統計や見解を示すものではなく、これらの機関が内容を保証するものでもありません。
- **内容の正確さについて。** 掲載する内容には注意を払っていますが、その正確性、完全性、最新性を保証するものではありません。指標はすべて検討中の草案であり、誤りが含まれることがあります。内容は、予告なく変更または削除することがあります。正確な値や最新の情報は、各データの公表元でご確認ください。
- **利用の目的について。** 個々の医療機関や地域の医療の質・優劣を評価するものではありません。受診する医療機関の選択や、病気・けがの際の判断には使用しないでください。
- **質問窓口について。** サイトの質問窓口の回答は生成AIが作るため、誤りや不正確な内容が含まれることがあります。
- **損害について。** このリポジトリやサイトの利用、またはその内容に基づく判断や行動によって生じたいかなる損害についても、運営者および指標の作成者は、一切の責任を負いません。ご利用は、ご自身の判断と責任でお願いいたします。リンク先の外部サイトの内容についても、責任を負いません。

## 出典とライセンス

- 元データの出典表記は [docs/attribution.md](docs/attribution.md) を参照。元データ自体はこのリポジトリに含めません。
- コード：MIT License（[LICENSE](LICENSE)）
- 指標カードと文書：CC BY 4.0（[LICENSE-docs.md](LICENSE-docs.md)）
- 引用：[CITATION.cff](CITATION.cff)
