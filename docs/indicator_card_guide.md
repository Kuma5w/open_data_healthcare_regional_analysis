# 指標カードの書き方

指標カードは、指標の定義と、**作成者がその指標で何を見ようとしたか**を残すための文書です。サイトの解説チャットボットは、カードに書かれたことだけを根拠に答えます。カードに書かれていない質問には「作成者の説明はありません」と答えるので、答えられなかった質問はカードを書き足すきっかけになります。

形式は `schemas/indicator_card.schema.json` で決まっていて、`chiiki-od check` で検証されます。

## 各欄の書き方

| 欄 | 書くこと |
|---|---|
| `name` | 日本語の正式名。単位まで含める（「65歳以上人口1万人あたり訪問介護事業所数」） |
| `unit_of_analysis` / `unit_note` | 集計単位（複数の単位を切り替えるときは初期表示の単位）。政令市・特別区・構想区域をどう扱うか。切り替えられる単位と、それぞれのまとめ方 |
| `numerator` / `denominator` | 何を数え、何で割るか。重複の除き方や除外条件も。データの時点 |
| `datasets` | 分子・分母のほかに使うデータセットのid（任意）。結果のファイルの「使ったデータ」に、ここに書いたものも出る |
| `intent` | この指標で何を見たいのか。地域医療構想のどの議論に使うつもりか |
| `why_this_denominator` | なぜこの分母か。検討して選ばなかった候補と、その理由 |
| `interpretation` | 値が大きい・小さいときに言えること、言えないこと |
| `caveats` | データの限界、時点のずれ、小地域での不安定さ、コードの扱い |
| `alternatives` | 関連する別の指標と、どういうときにそちらを使うか |
| `output` | 計算結果の表の読み方（サイトの「結果を見る」で使う） |
| `hidden_from_site` | 一時的にサイトに出さないときだけ書く（下の「サイトに一時的に出さない」） |
| `formerly` | 以前は別のidだった指標をまとめたときだけ書く（下の「集計単位を切り替える」） |

長い文（`intent`・`why_this_denominator`・`interpretation`・`unit_note` など）は、`>` で折り返して書いてかまいません。YAML の `>` は行の継ぎ目を半角スペースにしますが、和文どうしや和文の句読点・括弧の前後の継ぎ目は、読み込むときに詰めます（`chiiki_od.specs`。英数字との継ぎ目の空白は残ります）。行の中に書いた空白はそのまま残るので、和文の途中には空白を入れないでください。

### サイトに一時的に出さない（`hidden_from_site`）

作成者の確認を待つ間など、指標をサイトに出したくないときは、カードに次のように書きます。

```yaml
hidden_from_site:
  reason: 作成者の確認が済むまで、サイトに出さない
  since: "2026-11-27"
```

- カタログ・「結果を見る」・質問窓口から外れます。`chiiki-od list` には「（サイトに出していない）」と出ます。
- `site/results/` にその指標の結果を置くと公開されてしまうので、消してください。残っていると `chiiki-od check` がエラーにします。`chiiki-od results` を引数なしで実行したときも作りません。
- これはサイトに出さないだけです。カードとスクリプトは公開のリポジトリに残り、過去の結果も履歴から見られます。
- 戻すときは、この欄を消し、`chiiki-od results <id>` で結果を作り直してから `chiiki-od catalog` を実行します。カードとスクリプトを変えていなければ、結果は隠したときのコミットの1つ前から取り出しても構いません。

## よい `intent` と、足りない `intent`

足りない例：

> 訪問介護事業所の数を人口で割った指標。

これは計算式を言い直しているだけで、なぜ作ったのかが分かりません。

よい例：

> 在宅で暮らす高齢者を支える訪問介護の拠点が、地域によってどれくらい偏っているかを、全国で同じ方法で比べるための入口の指標。新たな地域医療構想で在宅医療・介護の受け皿を議論するとき、まず「拠点が少ない地域」を見つける目的で作った。供給量そのものではなく、拠点の分布を見ている。

「何を見たいか」「どの議論で使うか」「何を見ていないか」の3点があると、読む人も、チャットボットも、指標の使いどころを間違えにくくなります。

## よい `why_this_denominator`

分母の選び方は、研究者によって考えが分かれやすいところです。選んだ理由だけでなく、**選ばなかった候補とその理由**を書いてください。

> 需要に最も近いのは要介護認定者数だが、認定率そのものに地域差があり、それが指標に混ざる。まずは人口を分母にして拠点の分布を比べ、認定者数を分母にした版は別の指標として並べる方針にした。

別の分母のほうがよいと考える人は、その指標を別に登録し、互いに `alternatives` で参照します。

## `caveats` に書くことの例

- 時点のずれ（分子は6月末、分母は1月1日 など）
- 小地域での不安定さ（人口の少ない町村では1件の差で値が大きく動く）
- コードの扱い（政令市の区、都道府県コードの行、市町村合併）
- 欠損の扱い（「未報告又はデータ不備」「－」をゼロにしていないこと）
- 定義の変更（年度によって報告項目や選択肢が変わる）

## `output`：結果の表の読み方

サイトの「結果を見る」は、この欄を使って表・グラフ・CSVを出します。計算スクリプトが返す表の**すべての列**を `columns` に書きます（書き漏れがあると `chiiki-od results` がエラーにします）。

```yaml
output:
  area_code: municipality_code5     # 地域コードの列（先頭2桁が都道府県コード、文字列）
  area_name: municipality_name      # 地域名の列
  value: offices_per_10k_65plus     # 指標の値の列
  numerator: offices                # 分子の列（都道府県計・全国計に使う）
  denominator: pop_65plus           # 分母の列
  scale: 10000                      # 分子÷分母に掛ける数
  digits: 3                         # 値を表示する小数点以下の桁数
  unit: 事業所／65歳以上人口1万人
  columns:
    - {name: municipality_code5, label: 市区町村コード}
    - {name: municipality_name, label: 市区町村名}
    - {name: offices, label: 訪問介護事業所数, unit: 事業所}
    - {name: pop_65plus, label: 65歳以上人口, unit: 人}
    - {name: offices_per_10k_65plus, label: 65歳以上人口1万人あたり事業所数, unit: 事業所／1万人}
```

- `numerator`・`denominator`・`scale` を書くと、都道府県計と全国計（分子の合計 ÷ 分母の合計 × scale）を出します。割合や人口あたりの指標では書いてください。書かない場合は中央値だけを出します。
- `label` はCSVの見出しにもなります。単位は `unit` に分けて書きます。
- `na_label`（任意）は、値が欠損のセルにサイトの表で出す文字です（書かなければ「—」）。公表元が少ない件数を伏せている列などに使います（例：`dpc_discharges_per_100k` の MDC別の件数の「10未満」）。CSV は空欄のままです。
- `note`（任意）は、結果を読むときに必ず見てほしい注釈（値の求め方など）です。「結果を見る」の値のすぐ上と、保存した図・印刷に出ます。ほかの注意点は `caveats` に書きます。
- `conditions`（任意）は、計算の条件と限界です。別の方法で計算した値と違う理由を示したいときに書きます。`note` のすぐ下に折りたたんで出し、印刷では開いた形で出ます（例：`drive_60min_acute_a_pop_share`）。`title`（必須）・`lead`（説明）・`rows`（表の行。`item` 条件、`this` この計算、`other` ほかの計算）・`this_label`・`other_label`（列の見出し）・`limits`（限界の箇条書き）を書けます。

### 集計単位を切り替える（`units`・`unit_columns`）

同じ指標を、市区町村・二次医療圏・構想区域・都道府県・医療機関のように複数の単位で見られるときは、単位ごとに別のカードを作らず、1枚のカードに `units` を書きます（2026-11-30 から。それまでの構想区域版のカードはまとめた）。サイトの「結果を見る」に「単位」の切り替えが出ます。

```yaml
unit_of_analysis: koso_kuiki      # 初期表示の単位（units の先頭と同じ）
output:
  units: [koso_kuiki, secondary_medical_area, municipality, prefecture, facility]
  area_code: area_code            # units を書くときは、地域の列は area_code・area_name にする
  area_name: area_name
  value: recovery_share_pct
  ...
  columns:                        # どの単位にも共通する列
    - {name: area_code, label: 地域コード}   # 見出しはサイトとCSVで単位に合わせて付け直す（構想区域コード など）
    - {name: area_name, label: 地域名}
    - ...
  unit_columns:                   # 特定の単位だけにある列（area_name のすぐ後ろに入る）
    facility:
      - {name: koso_kuiki_name, label: 構想区域}
```

- 計算スクリプトの `compute` は引数 `unit` を受け取り、どの単位でも `area_code`・`area_name` と `columns` の列を返します。`unit` の既定値は `units` の先頭にします（テストで確かめています）。
- まとめ方は共通処理を使います。市区町村の件数を人口あたりにするなら `chiiki_od.areas.rate_by_unit`、病床機能報告の病床なら `chiiki_od.bfr.beds_by_function`。二次医療圏・構想区域は `reference/koso_kuiki.csv`（令和7年度の構想区域マスタ）で市区町村（政令市は区）をまとめます。
- 医療機関の単位（`facility`）の `area_code` は「都道府県コード-オープンデータ医療機関コード」です（先頭2桁で都道府県を絞り込むため）。医療機関の単位には地図を出しません。
- `chiiki-od results <id>` は、すべての単位の結果を1つの JSON に入れ、CSV は初期表示の単位を `<id>.csv`、ほかの単位を `<id>.<単位>.csv` に書きます。`chiiki-od run <id> --unit <単位>` で1つの単位だけ計算できます。
- 以前は別のidだった指標（構想区域版など）をまとめたときは、`formerly` に古いidと単位を書きます。サイトの古いリンク（`#ind-<古いid>`）が、まとめた指標のその単位に読み替えられます。

```yaml
formerly:
  - {id: recovery_bed_share_koso, unit: koso_kuiki}
```

### 値の種類を切り替える（`measures`）

「結果を見る」の「値」で、地図・グラフに使う値を切り替えられます。書かなければ、`value`（`numerator`・`denominator`・`scale` があれば率）と `numerator`（実数）の2つです。表とCSVには、どちらを選んでもすべての列が入ります。

```yaml
output:
  measures:                         # 先頭が初期表示
    - {column: recovery_share_pct, kind: rate}     # rate：都道府県計・全国計は分子と分母をそれぞれ合計して計算
    - {column: beds_recovery, kind: count, label: 実数}   # count：計は合計
```

- `kind` は `rate`（分子・分母の比）、`count`（実数）、`value`（そのほかの値。計を出さず中央値）と、次の3つ（どれも比）。
  - `adjusted`：年齢調整。分母は「需要人口」（分母の人口を、年齢・性別の構成による需要の違いで調整したもの）
  - `future`：2040年の需要あたり。分母は「2040年の需要人口」（需要人口 × 2040年の需要の伸び）
  - `area`：可住地面積あたり（100km²あたり）
- `adjusted`・`future`・`area` には `numerator`・`denominator`・`scale` を書きます（`rate` は省くと `output` のもの）。`note` に書いた説明は、サイトで値の種類を切り替えたときに出ます。
- 値の種類ごとに、計算式（`formula`）・分母の内容（`denominator_description`）・分母のデータ（`denominator_datasets`、datasets/ の id）と時点（`denominator_as_of`。「、」で区切ると行を分けて出す）・なぜこの分母か（`why_this_denominator`）・読み方（`interpretation`）を書けます。サイトで値を切り替えると、ページの計算式・「分子と分母」の表の分母の行・「なぜこの分母か」・「読み方」が、その値の種類のものに変わります（実数なら見出しは「なぜ実数で見るか」）。書かなかった値の種類では、カードの `formula`・`denominator`・`why_this_denominator`・`interpretation` が出ます。質問窓口にも、表示中の値の種類の文を渡します。

```yaml
    - column: hospitals_adj
      kind: adjusted
      numerator: hospitals
      denominator: pop_adj
      scale: 100000
      formula: "病院数 ÷ 需要人口 × 100,000"
      denominator_description: "需要人口：総人口に、年齢・性別の構成から見込んだ入院の需要の比（全国＝1）を掛けたもの"
      denominator_datasets: [population_jumin_r8, patient_survey_r5_rates]
      denominator_as_of: "2026年1月1日（人口）、令和5年10月（受療率）"
      why_this_denominator: "高齢者の多い地域は入院の需要が大きく、…"
      interpretation: "値が大きいほど、年齢・性別の構成から見込んだ入院の需要に対して病院が多い。…"
```
- ボタンの名前（`label`）を省くと、`rate` は分母が人口のデータなら「人口あたり」、そうでなければ「割合」、`count` は「実数」、`adjusted` は「年齢調整」、`future` は「2040年の需要あたり」、`area` は「可住地面積あたり」になります。
- 都道府県計・全国計・四分位は、値の種類ごとに `chiiki-od results` が作ります。比の値の種類（`rate`・`adjusted`・`future`・`area`）には、比べる相手（全国・同じ都道府県・同じ地域類型）並みの数・差・比と、ファネルプロットの範囲・位置も作ります（[サイトの説明](site.md)の「比べる相手との差・比とファネルプロット」）。カードに書くことはありません。サイトでは新しい数値を計算しません。
- 偶然の増減で値がばらつくのではない比（推計人口の2040年 ÷ 2025年など）は、`funnel: false` と書くと、ファネルプロット（偶然の増減で起こりうる範囲と位置・「少数」）を作りません。比べる相手並みの数・差・比は作ります（例：`population_projection_2040`）。
- 値の種類に `units`（`output.units` のうち）を書くと、その単位にだけ出します。医療機関の単位に人口あたりの値を出さないとき、`rate` に `units: [koso_kuiki, secondary_medical_area, municipality, prefecture]` と書きます（例：`ambulance_per_100k`）。どの単位にも値の種類が1つ以上要ります。出さない値の種類の列と、その比の分子・分母の列が、その単位ですべて空なら、表と CSV から外します（計算スクリプトは空の列を返せばよい）。
- **同じ `kind` の値を2つ以上書けます**（機能区分ごとの稼働率、内訳の件数など）。サイトの「値」の欄には、書いた順に並びます。比（rate など）は、値ごとに `numerator`・`denominator`・`scale` を書きます（書かなければ `output` のもの）。列（`column`）は1つの値の種類にだけ使い、列名を `rate`・`count`・`value`・`adjusted`・`future`・`area` にはできません（`chiiki-od check` が止めます）。URL の `m=` は、その `kind` で最初の値なら `kind`（`m=count`）、2つ目からは列名（`m=occupancy_recovery_pct`）です。すでに結果にある列を値の種類に足すだけなら、カードの版（パッチ番号）を上げて `chiiki-od results --from-rows <id>` で作り直せます（元データは要りません。計算スクリプト・単位・列が同じときだけ）。
- 値が多いときは、値に `group`（組の名前）を書きます。サイトの「値」の欄では、同じ `group` の値が、その名前の見出しの下にまとまります。「値の種類を並べて見る」の表には、選んでいる値と同じ組の値だけが並びます（`group` のない値は、`group` のない値どうしで1つの組）。組に入れた値の `label` は短く書きます（欄には `label` だけが出る）。例：`dpc_discharges_per_100k`（MDC 別の件数、診療の内容別の件数）、`bed_occupancy`（機能区分ごと）、`home_visits_per_100k_75plus`（内訳）。
- 推移を持つ指標（`output.time`）では、値の種類ごとに推移が作られます（結果の `measure_series`）。計算スクリプトは、内訳の列も時点ごとに返します。例：`home_visits_per_100k_75plus_trend`。

#### 年齢調整・2040年の需要・可住地面積の列を作る（`chiiki_od.demand.add_measures`）

人口あたりの指標なら、計算スクリプトの最後で `demand.add_measures` を呼ぶと、3つの値の種類の列（と、その分母の列）が足されます。

```python
from chiiki_od import demand, iryo_shisetsu

def load_inputs(sample=False):
    return {"facilities": ..., "population": ..., **demand.load_inputs(iryo_shisetsu.POPULATION, sample=sample)}

def compute(facilities, population, ward_level=False, unit="municipality", **demand_tables):
    res, notes = iryo_shisetsu.per_population(...)
    res, more = demand.add_measures(
        res, unit, population, "pop_total", "hospitals", 100_000, 2, "inpatient", demand_tables, "hospitals",
        ward_level=ward_level,
    )
    return res, notes + more
```

- 重み（`inpatient`・`outpatient_medical`・`dental`・`psychiatric`・`ltc`）は、需要に近いものを選んでカードの注意点に書きます。患者調査（令和5年）の全国の受療率か、介護給付費等実態統計の全国の受給率です（`demand.WEIGHT_NOTES`）。分母が65歳以上・75歳以上の人口なら `min_age` を渡します。
- 足される列：`demand_ratio`（需要の比。全国＝1）、`pop_adj`（需要人口）、`<prefix>_adj`、`demand_growth_2040`（2040年の需要の伸び。2025年＝1）、`pop_2040_adj`、`<prefix>_2040`、`habitable_km2`（可住地面積）、`<prefix>_per_100km2`。カードの `output.columns` にも書きます（ほかのカードと同じ見出しにそろえる）。
- 計算の方法：期待数 = Σ（全国の性・年齢階級別の率 × 地域の性・年齢階級別人口）、需要人口 = 期待数 × （全国の分母の人口 ÷ 全国の期待数）。医師偏在指標の標準化受療率比と同じ間接法で、全国の値は人口あたりの値と同じになります。2040年の需要の伸びは、社人研の推計人口（令和5年推計）の2025年と2040年に同じ率を当てた期待数の比です。
- 使うデータ（`datasets:` に書く）：`patient_survey_r5_rates`、`ipss_projection_r5`、`municipal_base_2026`（介護の受給率を使うときは `ltc_recipients_r8` も）。

### 推移を持つ指標（`time`）

年度ごとの値を1つの表に縦に並べた指標では、時点の列を `time` に書きます。

```yaml
output:
  area_code: koso_kuiki_code
  ...
  time: fiscal_year        # 時点の列（"FY2020" などの文字列。並べ替えた順が時点の順になるように）
  time_stat: mean          # 任意。推移のグラフの全国・都道府県の線（pooled＝計、median＝中央値、mean＝平均）
```

- 表・地図・棒グラフ・都道府県計は、**最新の時点**の行で作ります。CSV にはすべての時点の行が入ります。
- 「結果を見る」に推移の折れ線グラフが出ます（全国、選んだ都道府県、強調した地域を3つまで）。
- 全国・都道府県の線が計（`time_stat: pooled`、または省略して分子・分母があるとき）なら、**分子・分母・値の3本の線**（最初の時点＝100の指数）も出ます。値の変化が分子の増減によるものか、分母の増減によるものかを読み分けるためです。合計と指数は `chiiki-od results` が作り、結果のファイルの `series.index`（`national`・`by_pref`・`areas` ごとに `numerator`・`denominator` と `numerator_index`・`denominator_index`・`rate_index`）に入れます。
- `time_stat` を省くと、`numerator`・`denominator` があれば計、なければ中央値です。病院ごとの点数のように、計がない値の平均を見たいときは `mean` にします。

### 地図とチャットからの切り替え

`output` があると、「結果を見る」に塗り分け地図も出ます。地図に載せるには、次の2つが必要です。

- **集計単位に地図の境界があること**：境界があるのは、単位が `municipality`（市区町村。政令市は市でも区でもよい）、`designated_city_ward`（政令市の区）、`secondary_medical_area`（二次医療圏）、`koso_kuiki`（構想区域）、`prefecture`（都道府県）のときです。`facility`・`ward_unit` は境界がないため、地図は出ません（グラフと表は出ます）。二次医療圏は構想区域とコードの多くが同じですが、秋田県・三重県で区切りが違うので、専用の層を使います。
- **地域コードが境界のコードと一致すること**：境界は、令和8年1月1日の市区町村と、令和7年度病床機能報告の構想区域マスタ（`reference/koso_kuiki.csv`）の構想区域・二次医療圏です。コードは市区町村が5桁、二次医療圏・構想区域が4桁、都道府県が2桁の文字列です。古い時点のデータで合併前のコードが残っていると、その地域は地図で「値なし」になります。結果のコードのうち境界にあるものが9割に満たないと、地図そのものを出しません。`chiiki-od check` が、地図に出ない地域とその理由を注意として示します。

色の区切りは、`chiiki-od results` が計算した全国の四分位をそのまま使うので、カードに書くことはありません。

質問窓口に「熊本市を表示して」のように書くと、`area_name` の列の名前と照合して地域を選びます。「二次医療圏ごとに」「医療機関ごとに」で単位を、「実数で」「人口あたりで」で値の種類を切り替えます。表示中の単位にない地域名（構想区域の表示中に市町村名）を書くと、その名前のある単位に切り替えます。地域名は都道府県の中で区別できる名前にしてください（政令市の区は「中央区」ではなく「札幌市中央区」）。都道府県名やコードは名前に含めないでください（「熊本県熊本市」「43100 熊本市」では照合できません）。
