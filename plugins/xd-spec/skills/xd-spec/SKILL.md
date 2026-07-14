---
name: xd-spec
description: Use when coding from Adobe XD designs, when user provides XD share URLs, mentions カンプ/ピクセルパーフェクト/XD, or before writing any CSS/Sass values from a design comp.
---

## 概要

Adobe XD の AGC ファイルからコーディング仕様書を生成し、数値ズレ・要素見落としを防ぐ。  
**このスキルを呼ぶ前に CSS/Sass の数値を書き始めてはならない。**

---

## ワークフロー

### ステップ 1: AGC を取得する

**既にあれば使う:**

```bash
ls /private/tmp/graphicContent.agc
```

存在すれば ステップ 2 へ。

**なければ Playwright で取得する:**

```python
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()

    agc_data = {}

    def handle_response(response):
        if 'graphicContent.agc' in response.url:
            try:
                agc_data['content'] = response.body()
                agc_data['url'] = response.url
            except Exception:
                pass

    page.on('response', handle_response)
    page.goto('https://xd.adobe.com/view/〈UUID〉/specs/', wait_until='networkidle')

    if agc_data:
        with open('/private/tmp/graphicContent.agc', 'wb') as f:
            f.write(agc_data['content'])
        print('保存完了:', agc_data['url'])
    else:
        print('AGC が見つかりませんでした')
    browser.close()
```

> AGC は JSON（UTF-8 テキスト）または zip アーカイブの両方がある。  
> スクリプトは両方に自動対応している。

**コンポーネント分割形式への対処（SP カンプ等）:**

XD の共有 URL によっては `graphicContent.agc` という URL が現れない（800px 幅などのコンポーネント分割形式）。その場合は全レスポンスを傍受し、目的のアートボード ID（specs 画面の URL やレスポンス JSON から特定）を含むものを探して保存する。

**AGC はプロジェクトの `docs/xd-spec/` にコピーし、必ずサイズを検証する:**

```bash
cp /private/tmp/graphicContent.agc docs/xd-spec/<名前>.agc
wc -c docs/xd-spec/*.agc   # 0 バイトなら保存失敗。後日の照合に使えない
```

（実案件で PC 用 AGC コピーが 0 バイトのまま気づかれず、後日の照合に使えなかった事例がある）

---

### ステップ 2: アートボード一覧を確認する

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/skills/xd-spec/scripts/extract_agc.py --list
```

出力例:

```
# アートボード一覧
- **10.トップページ**  (1500 × 11201)
```

---

### ステップ 3: 仕様書を生成する

```bash
# 特定アートボードの全ノードを仕様書出力
python3 ${CLAUDE_PLUGIN_ROOT}/skills/xd-spec/scripts/extract_agc.py \
  --spec "10.トップページ" > docs/xd-spec/top.md

# 名前で特定ノードを検索
python3 ${CLAUDE_PLUGIN_ROOT}/skills/xd-spec/scripts/extract_agc.py \
  --node "利用者の声"

# 別の AGC ファイルを使う
python3 ${CLAUDE_PLUGIN_ROOT}/skills/xd-spec/scripts/extract_agc.py \
  --agc /path/to/other.agc --list
```

仕様書は `docs/xd-spec/<アートボード名>.md` に保存する。

---

### ステップ 4: コーディングルール

- **仕様書の数値のみ使用する。推測・流用・仮置き禁止。**
- 数値が取れなかった場合はユーザーに XD パネルの値を聞く（推測で埋めない）
- 使い捨ての抽出コードを書くことを**明示的に禁止**する。  
  スクリプトに不足があれば `extract_agc.py` 自体を修正する

---

### ステップ 5: 対応表を map.json で作る（実装完了時）

仕様書の全ノード ↔ DOM セレクタの対応を `docs/xd-spec/<アートボード名>-map.json` に記録する。

```json
[
  { "node": "長方形 9764", "selector": ".banner__accent-bar" },
  { "node": "AdobeStock_1259294830_Preview", "selector": ".voice__photo img" },
  { "node": "装飾線", "selector": null, "skip": true, "reason": "SP では非表示の仕様" }
]
```

- `node`: `extract_agc.py` が出力するノード名と一致させる
- `skip: true` は `reason` 必須。未実装ノードを理由なく残さない構造にする
- 対応表にないノードを残したまま完了報告しない

---

### ステップ 6: ゴールループ（差分ゼロまで繰り返す）

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/skills/xd-spec/scripts/verify_dom.py \
  --agc docs/xd-spec/<名前>.agc \
  --artboard "10.トップページ" \
  --map docs/xd-spec/top-map.json \
  --url http://localhost:8080/ \
  --viewport 1500
```

- exit 0（差分ゼロ）がゴール判定。差分があれば修正 → 再実行
- **3周しても残る差分は停止し、残差分と原因を報告する**
- 不足はその場限りのコードで対処せず `verify_dom.py` 自体を修正して育てる
- 段階導入時は `--allow-unmapped` で未登録ノードを差分から除外できる（件数は報告される）

```
# よく使うオプション
--scale 0.5      # SP 2x カンプの仕様値を 1/2 換算
--tolerance 2    # 許容誤差を 2px に緩める
--allow-unmapped # 未登録ノードを差分に含めない
```

---

## AGC 構造の読み方（extract_agc.py に焼き込み済みの知見）

| CSS プロパティ | AGC の格納場所 |
|---|---|
| `font-size` | `meta.ux.rangedStyles[0].fontSize` |
| `letter-spacing` | `charSpacing ÷ 1000 × fontSize`（px 換算） |
| `font-weight` | `meta.ux.rangedStyles[0].fontStyle`（Regular=400, Medium=500, Bold=700） |
| テキスト `color` | `meta.ux.rangedStyles[0].fill.value`（ARGB int → hex 変換） |
| シェイプ `color` | `style.fill.color.value.{r,g,b}`（0〜255） |
| `width` / `height` | `meta.ux.width/height` → `shape.width/height` → path バウンディングボックス の優先順 |
| `border-radius` | `shape.r` 配列（[tl, tr, br, bl]）または `style.cornerRadius` |
| ストローク | `style.stroke`（`type: 'none'` は無効） |

> ⚠️ `text.paragraphs[].lines[][].attributes` はテキスト属性の格納場所では**ない**。必ず `meta.ux.rangedStyles` を参照する。

---

## 座標の読み方

- アートボード直下の子ノードは **グローバル座標**（XD キャンバス全体での絶対座標）を持つ
- 深くネストしたノードは親からの**相対座標**を持つ
- スクリプトが `累積 tx/ty - artboard.x/y` で**アートボード内絶対座標**に変換する
- 「親からの相対」欄が padding/margin 計算の根拠になる

---

## SP カンプの換算

SP アートボードが 2 倍幅（750px 等）の場合、全数値を **1/2** で換算する。

```
font-size: 28px（AGC） → 14px（実装）
padding: 40px（AGC） → 20px（実装）
```

---

## スクリプトオプション早見表

```
# extract_agc.py
python3 extract_agc.py --list                     # アートボード一覧
python3 extract_agc.py --spec "アートボード名"     # 全ノード仕様書
python3 extract_agc.py --node "要素名（部分一致）" # ノード検索
python3 extract_agc.py --agc /path/to/file.agc    # AGC ファイル指定

# verify_dom.py
python3 verify_dom.py \
  --agc <AGCファイル> --artboard "アートボード名" \
  --map <map.json> --url <URL>
  [--scale 0.5] [--tolerance 1] [--viewport 1500] [--allow-unmapped]
# exit 0: 差分ゼロ / exit 1: 差分あり / exit 2: 実行エラー
```
