# xd-spec プラグイン

Adobe XD のAGCファイルから CSS コーディング仕様書を生成し、実装後の DOM とピクセル単位で照合するスキルです。

---

## 何ができるか

1. **仕様書生成** (`extract_agc.py`): AGC ファイルを解析し、各ノードの座標・サイズ・色・フォントを Markdown 仕様書として出力する
2. **DOM 照合** (`verify_dom.py`): 仕様書の数値と実装後の DOM をノードごとに比較し、ズレを一覧化する

カンプ実装時に「数値の根拠がない」「目分量で合わせた」という状況をなくすことが目的です。

---

## 要件

- Python 3.8 以上
- Playwright（`verify_dom.py` 使用時のみ）

```bash
pip install playwright
playwright install chromium
```

---

## インストール

```bash
/plugin install xd-spec
```

---

## 使い方

スキルの呼び出しは Claude Code のチャットで `/xd-spec` と入力するか、Adobe XD の URL・AGC ファイルについて話しかけると自動でスキルが起動します。

### スクリプトの直接実行

```bash
# アートボード一覧を確認
python3 ${CLAUDE_PLUGIN_ROOT}/skills/xd-spec/scripts/extract_agc.py --list

# 仕様書を生成（標準出力 → ファイルに保存）
python3 ${CLAUDE_PLUGIN_ROOT}/skills/xd-spec/scripts/extract_agc.py \
  --spec "10.トップページ" > docs/xd-spec/top.md

# ノード名で検索
python3 ${CLAUDE_PLUGIN_ROOT}/skills/xd-spec/scripts/extract_agc.py \
  --node "利用者の声"

# DOM 照合（Playwright が必要）
python3 ${CLAUDE_PLUGIN_ROOT}/skills/xd-spec/scripts/verify_dom.py \
  --agc docs/xd-spec/top.agc \
  --artboard "10.トップページ" \
  --map docs/xd-spec/top-map.json \
  --url http://localhost:8080/ \
  --viewport 1500
```

### よく使うオプション

```
# extract_agc.py
--agc /path/to/file.agc   # AGC ファイルを指定（デフォルト: /private/tmp/graphicContent.agc）
--list                     # アートボード一覧
--spec "アートボード名"     # 全ノード仕様書
--node "要素名（部分一致）" # ノード検索

# verify_dom.py
--scale 0.5      # SP 2x カンプの仕様値を 1/2 換算
--tolerance 2    # 許容誤差を 2px に緩める
--allow-unmapped # 未登録ノードを差分に含めない
```

---

## FAQ

**Q: AGC ファイルはどこから入手する？**  
A: Adobe XD の共有 URL（`xd.adobe.com/view/...`）を Playwright で開くと `graphicContent.agc` がネットワーク経由で取得できます。SKILL.md のステップ 1 に取得手順が記載されています。

**Q: zip 形式の AGC に対応しているか？**  
A: はい。`extract_agc.py` は JSON と zip アーカイブの両形式に自動対応しています。

**Q: SP（スマートフォン）カンプの場合は？**  
A: `--scale 0.5` を指定することで 2x カンプの数値を自動で半分に換算します。

---

## 免責事項・保守方針

- **動作保証なし**: 現状渡し（as-is）での提供です。
- **Issue・PR への対応は約束しません。**
- **Adobe XD 側の変更で動かなくなる可能性があります。** AGC ファイル仕様は非公開であり、XD のアップデートにより予告なく動作しなくなることがあります。
- ライセンスは [MIT](../../LICENSE) です。

---

## ライセンス

[MIT License](../../LICENSE) — Copyright (c) 2026 and082 llc
