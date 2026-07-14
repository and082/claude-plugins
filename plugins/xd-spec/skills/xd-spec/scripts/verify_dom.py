#!/usr/bin/env python3
"""
verify_dom.py - XD 仕様書 ↔ DOM 照合スクリプト

使い方:
  python3 verify_dom.py --agc <AGCファイル> --artboard "10.トップページ" \
    --map docs/xd-spec/top-map.json --url http://localhost:8080/ \
    [--scale 0.5] [--tolerance 1] [--viewport 1500] [--allow-unmapped]

exit code: 0 = 差分ゼロ, 1 = 差分あり, 2 = 実行エラー
"""

import sys
import json
import argparse
from pathlib import Path

# extract_agc.py を同一ディレクトリからモジュールとして import
sys.path.insert(0, str(Path(__file__).parent))
from extract_agc import load_agc, get_nodes_for_artboard


def main():
    parser = argparse.ArgumentParser(
        description='XD 仕様書（AGC）↔ DOM を照合する'
    )
    parser.add_argument('--agc', required=True,
                        help='AGC ファイルパス')
    parser.add_argument('--artboard', required=True,
                        help='アートボード名（部分一致）')
    parser.add_argument('--map', required=True, dest='map_file',
                        help='map.json ファイルパス')
    parser.add_argument('--url', required=True,
                        help='照合対象の URL')
    parser.add_argument('--scale', type=float, default=1.0,
                        help='仕様値へのスケール係数（SP 2x カンプなら 0.5）')
    parser.add_argument('--tolerance', type=float, default=1.0,
                        help='サイズ許容誤差 px（デフォルト: 1）')
    parser.add_argument('--viewport', type=int, default=1500,
                        help='ビューポート幅 px（デフォルト: 1500）')
    parser.add_argument('--allow-unmapped', action='store_true',
                        help='未登録ノードを差分に含めず件数のみ報告する')
    args = parser.parse_args()

    # --- AGC 読み込み ---
    try:
        data = load_agc(args.agc)
    except Exception as e:
        print(f"エラー: AGC 読み込み失敗: {e}", file=sys.stderr)
        sys.exit(2)

    # --- アートボードノード抽出 ---
    try:
        agc_nodes, _ab_info = get_nodes_for_artboard(data, args.artboard)
    except ValueError as e:
        print(f"エラー: {e}", file=sys.stderr)
        sys.exit(2)

    # --- map.json 読み込み ---
    try:
        with open(args.map_file, 'r', encoding='utf-8') as f:
            map_entries = json.load(f)
    except Exception as e:
        print(f"エラー: map.json 読み込み失敗: {e}", file=sys.stderr)
        sys.exit(2)

    # skip エントリに reason が必須
    for entry in map_entries:
        if entry.get('skip') and not entry.get('reason'):
            print(f"エラー: skip エントリに reason がありません: {entry.get('node')}", file=sys.stderr)
            sys.exit(2)

    # --- AGC ノードを名前 → 情報の辞書にする ---
    agc_node_map = {}
    dup_names = set()
    for n in agc_nodes:
        if n['name'] in agc_node_map:
            dup_names.add(n['name'])
        agc_node_map[n['name']] = n
    if dup_names:
        print(f"警告: AGC に同名ノードが {len(dup_names)} 種あります（同名は最後の1件で照合）: "
              + ', '.join(sorted(dup_names)[:5]) + ('…' if len(dup_names) > 5 else ''),
              file=sys.stderr)

    # map.json に登録されたノード名セット
    mapped_node_names = {e['node'] for e in map_entries}

    # --- Playwright で DOM 照合 ---
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("エラー: playwright がインストールされていません。`pip install playwright` を実行してください。", file=sys.stderr)
        sys.exit(2)

    diffs = []  # {'kind', 'node', 'selector', 'spec', 'actual'}

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={'width': args.viewport, 'height': 900})
            page.goto(args.url, wait_until='networkidle')

            for entry in map_entries:
                node_name = entry['node']
                selector = entry.get('selector')
                skip = entry.get('skip', False)

                if skip:
                    continue

                # map の node 名が AGC に存在しない（誤記）→ 黙って通さない
                if node_name not in agc_node_map:
                    diffs.append({
                        'kind': '仕様書に該当なし',
                        'node': node_name,
                        'selector': selector or '-',
                        'spec': '-',
                        'actual': 'map.json の node 名が AGC に見つからない（誤記?）',
                    })
                    continue

                # selector が null で skip なし → 欠落扱い
                if selector is None:
                    diffs.append({
                        'kind': '欠落',
                        'node': node_name,
                        'selector': '(selector が null)',
                        'spec': '-',
                        'actual': 'セレクタ未指定',
                    })
                    continue

                # DOM に要素が存在するか
                el = page.query_selector(selector)
                if el is None:
                    diffs.append({
                        'kind': '欠落',
                        'node': node_name,
                        'selector': selector,
                        'spec': '-',
                        'actual': '要素なし',
                    })
                    continue

                # テキストノードは存在チェックのみ（描画依存が大きいためサイズ照合しない）
                agc_node = agc_node_map.get(node_name)
                if agc_node and agc_node.get('type') == 'text':
                    continue

                # シェイプ・画像系: boundingBox でサイズ照合
                bbox = el.bounding_box()
                if bbox is None:
                    diffs.append({
                        'kind': '欠落',
                        'node': node_name,
                        'selector': selector,
                        'spec': '-',
                        'actual': 'boundingBox が null（非表示?）',
                    })
                    continue

                # AGC に対応ノードがない場合はサイズ照合不可 → スキップ
                if agc_node is None:
                    continue

                spec_w = agc_node.get('width')
                spec_h = agc_node.get('height')
                if spec_w is None or spec_h is None:
                    continue

                # scale 適用後の仕様値
                spec_w_scaled = spec_w * args.scale
                spec_h_scaled = spec_h * args.scale

                actual_w = bbox['width']
                actual_h = bbox['height']

                diff_w = abs(actual_w - spec_w_scaled)
                diff_h = abs(actual_h - spec_h_scaled)

                if diff_w > args.tolerance or diff_h > args.tolerance:
                    diffs.append({
                        'kind': 'サイズズレ',
                        'node': node_name,
                        'selector': selector,
                        'spec': f'{spec_w_scaled:.1f} × {spec_h_scaled:.1f}',
                        'actual': f'{actual_w:.1f} × {actual_h:.1f}',
                    })

            browser.close()

    except Exception as e:
        print(f"エラー: Playwright 実行失敗: {e}", file=sys.stderr)
        sys.exit(2)

    # --- 未登録ノード（仕様書にあって map に載っていないもの） ---
    unmapped_nodes = [
        n for n in agc_nodes
        if n['name'] not in mapped_node_names
    ]
    unmapped_count = len(unmapped_nodes)

    if not args.allow_unmapped and unmapped_count > 0:
        for n in unmapped_nodes:
            diffs.append({
                'kind': '対応表未登録',
                'node': n['name'],
                'selector': '-',
                'spec': '-',
                'actual': f"type={n.get('type', '?')}",
            })

    # --- 出力 ---
    print("## 照合差分レポート\n")

    if diffs:
        print(f"| 種別 | ノード名 | セレクタ | 仕様値 | 実測値 |")
        print(f"|---|---|---|---|---|")
        for d in diffs:
            print(f"| {d['kind']} | {d['node']} | `{d['selector']}` | {d['spec']} | {d['actual']} |")
        print()
        if args.allow_unmapped and unmapped_count > 0:
            print(f"（未登録ノード: {unmapped_count} 件 — --allow-unmapped により差分から除外）\n")
        sys.exit(1)
    else:
        print("差分ゼロ — 全チェック通過\n")
        if args.allow_unmapped and unmapped_count > 0:
            print(f"（未登録ノード: {unmapped_count} 件 — --allow-unmapped により差分から除外）\n")
        sys.exit(0)


if __name__ == '__main__':
    main()
