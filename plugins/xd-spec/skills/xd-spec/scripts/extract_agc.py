#!/usr/bin/env python3
"""
extract_agc.py - Adobe XD AGC ファイルから CSS 仕様書を生成するスクリプト

使い方:
  python3 extract_agc.py --list
  python3 extract_agc.py --spec "10.トップページ"
  python3 extract_agc.py --node "長方形 9764"
  python3 extract_agc.py --agc /path/to/file.agc --list
"""

import json
import sys
import argparse
import zipfile
import re
from pathlib import Path

DEFAULT_AGC = '/private/tmp/graphicContent.agc'


# ============================================================
# AGC 読み込み
# ============================================================

def load_agc(path):
    """AGC ファイルを読み込む。JSON（flat）または zip アーカイブの両方に対応。"""
    path = str(path)
    # まず JSON として試みる
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError):
        pass

    # zip として試みる
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            # graphicContent.agc または .json を優先
            candidates = [n for n in names if n.endswith('.agc') or n.endswith('.json')]
            if not candidates:
                candidates = names
            for name in candidates:
                try:
                    with zf.open(name) as f:
                        return json.load(f)
                except Exception:
                    continue

    raise ValueError(f"AGC ファイルを読み込めませんでした: {path}")


# ============================================================
# アートボード情報
# ============================================================

def get_artboard_map(data):
    """
    {uuid: {name, width, height, x, y}} を返す。
    data['artboards'] は {'href': '...', uuid: {...}} の形式。
    """
    result = {}
    for k, v in data.get('artboards', {}).items():
        if k == 'href':
            continue
        result[k] = v
    return result


def get_artboard_nodes(data):
    """
    {uuid: artboard_child_node} を返す。
    data['children'] の各要素は type='artboard' のノード。
    """
    result = {}
    for child in data.get('children', []):
        if child.get('type') == 'artboard':
            ab_id = child.get('id')
            result[ab_id] = child
    return result


# ============================================================
# 色変換
# ============================================================

def argb_int_to_hex(argb_int):
    """ARGB int (例: 4283382551 = 0xFF4F3B17) → '#4F3B17'"""
    b = argb_int & 0xFF
    g = (argb_int >> 8) & 0xFF
    r = (argb_int >> 16) & 0xFF
    return f'#{r:02X}{g:02X}{b:02X}'


def rgb_dict_to_hex(r, g, b):
    """RGB (0〜255) → '#RRGGBB'"""
    return f'#{int(round(r)):02X}{int(round(g)):02X}{int(round(b)):02X}'


# ============================================================
# サイズ取得
# ============================================================

def path_bounding_box(path_str):
    """
    SVG path 文字列からバウンディングボックス (width, height) を推定する。
    ベジェ制御点を含む全座標値をスキャンして min/max を求める近似値。
    """
    if not path_str:
        return None, None
    nums = [float(n) for n in re.findall(r'[-+]?\d+\.?\d*(?:[eE][-+]?\d+)?', path_str)]
    if len(nums) < 4:
        return None, None
    xs = nums[0::2]
    ys = nums[1::2]
    if not xs or not ys:
        return None, None
    w = max(xs) - min(xs)
    h = max(ys) - min(ys)
    return w, h


def get_node_size(node):
    """
    ノードの表示サイズ (w, h) を取得する。
    優先順: meta.ux.width/height → shape 固有フィールド → path バウンディングボックス
    戻り値: (float|None, float|None)
    """
    meta_ux = node.get('meta', {}).get('ux', {})
    w = meta_ux.get('width')
    h = meta_ux.get('height')
    if w is not None and h is not None:
        return float(w), float(h)

    shape = node.get('shape', {})
    stype = shape.get('type')

    if stype == 'rect':
        sw = shape.get('width')
        sh = shape.get('height')
        if sw is not None and sh is not None:
            return float(sw), float(sh)

    elif stype == 'circle':
        r = shape.get('r', 0)
        return float(r) * 2, float(r) * 2

    elif stype == 'polygon':
        sw = shape.get('uxdesign#width')
        sh = shape.get('uxdesign#height')
        if sw is not None and sh is not None:
            return float(sw), float(sh)

    elif stype == 'line':
        x1 = shape.get('x1', 0)
        y1 = shape.get('y1', 0)
        x2 = shape.get('x2', 0)
        y2 = shape.get('y2', 0)
        return abs(float(x2) - float(x1)), abs(float(y2) - float(y1))

    elif stype in ('path', 'compound'):
        path_str = shape.get('path', '')
        if not path_str and stype == 'compound':
            # compound は children を持つ場合がある
            for sub in shape.get('children', []):
                path_str = sub.get('path', '')
                if path_str:
                    break
        w, h = path_bounding_box(path_str)
        if w is not None:
            return w, h

    return None, None


def fmt_size(w, h):
    """サイズを '130 × 132' 形式でフォーマット。"""
    if w is None or h is None:
        return '不明'
    # 小数部が 0 に近い場合は整数表示
    wf = int(w) if abs(w - int(w)) < 0.05 else round(w, 1)
    hf = int(h) if abs(h - int(h)) < 0.05 else round(h, 1)
    return f'{wf} × {hf}'


def compute_group_bbox(descendants):
    """
    子孫ノードのバウンディングボックス union からグループのサイズを計算する。
    サイズが確定している（width/height が None でない）子孫ノードのみ対象。
    戻り値: (width, height) または (None, None)
    """
    xs_min, xs_max, ys_min, ys_max = [], [], [], []
    for d in descendants:
        dw = d.get('width')
        dh = d.get('height')
        if dw is None or dh is None:
            continue
        dx = d.get('abs_x')
        dy = d.get('abs_y')
        if dx is None or dy is None:
            continue
        xs_min.append(dx)
        xs_max.append(dx + dw)
        ys_min.append(dy)
        ys_max.append(dy + dh)
    if not xs_min:
        return None, None
    return max(xs_max) - min(xs_min), max(ys_max) - min(ys_min)


# ============================================================
# 塗り・ストローク・角丸・不透明度
# ============================================================

def get_fill_info(node):
    """塗り情報を {'type', 'hex'|'uid', ...} の dict で返す。"""
    style = node.get('style', {})
    fill = style.get('fill', {})
    ftype = fill.get('type') if fill else None

    if not fill or ftype == 'none':
        return {'type': 'none'}

    if ftype == 'solid':
        color = fill.get('color', {})
        value = color.get('value', {})
        if isinstance(value, dict):
            r = value.get('r', 0)
            g = value.get('g', 0)
            b = value.get('b', 0)
            return {'type': 'solid', 'hex': rgb_dict_to_hex(r, g, b)}
        elif isinstance(value, int):
            return {'type': 'solid', 'hex': argb_int_to_hex(value)}

    if ftype == 'pattern':
        pat = fill.get('pattern', {})
        ux = pat.get('meta', {}).get('ux', {})
        uid = ux.get('uid', '')
        orig_w = pat.get('width', '')
        orig_h = pat.get('height', '')
        return {'type': 'image', 'uid': uid, 'orig_w': orig_w, 'orig_h': orig_h}

    if ftype == 'gradient':
        return {'type': 'gradient'}

    return {'type': ftype or 'unknown'}


def get_stroke_info(node):
    """ストローク情報を dict で返す。なければ（または type=none の場合は）None。"""
    style = node.get('style', {})
    stroke = style.get('stroke', {})
    if not stroke:
        return None
    # type: 'none' は無効なストローク
    if stroke.get('type', '') == 'none':
        return None
    color = stroke.get('color', {}) or {}
    value = color.get('value', {})
    if isinstance(value, dict):
        r = value.get('r', 0)
        g = value.get('g', 0)
        b = value.get('b', 0)
        hex_color = rgb_dict_to_hex(r, g, b)
    elif isinstance(value, int):
        hex_color = argb_int_to_hex(value)
    else:
        hex_color = None
    width = stroke.get('width', '')
    return {'hex': hex_color, 'width': width}


def get_corner_radius(node):
    """
    角丸を文字列で返す。なければ None。
    shape.r [tl, tr, br, bl] または style.cornerRadius を参照。
    """
    shape = node.get('shape', {})
    r = shape.get('r')
    if r is not None:
        if isinstance(r, list) and len(r) == 4:
            vals = [round(v, 1) for v in r]
            if len(set(vals)) == 1:
                v = vals[0]
                return str(int(v) if v == int(v) else v)
            return f'{vals[0]}px {vals[1]}px {vals[2]}px {vals[3]}px'
        v = round(float(r), 1)
        return str(int(v) if v == int(v) else v)

    style = node.get('style', {})
    cr = style.get('cornerRadius')
    if cr is not None:
        if isinstance(cr, dict):
            tl = cr.get('topLeft', 0)
            tr = cr.get('topRight', 0)
            br = cr.get('bottomRight', 0)
            bl = cr.get('bottomLeft', 0)
            vals = [round(v, 1) for v in [tl, tr, br, bl]]
            if len(set(vals)) == 1:
                v = vals[0]
                return str(int(v) if v == int(v) else v)
            return f'{vals[0]}px {vals[1]}px {vals[2]}px {vals[3]}px'
        v = round(float(cr), 1)
        return str(int(v) if v == int(v) else v)

    return None


def get_opacity(node):
    style = node.get('style', {})
    return style.get('opacity', 1.0)


# ============================================================
# テキスト情報
# ============================================================

FONT_WEIGHT_MAP = {
    'Regular': 400,
    'Light': 300,
    'Medium': 500,
    'SemiBold': 600,
    'Bold': 700,
    'ExtraBold': 800,
    'Black': 900,
}


def get_text_info(node):
    """
    テキストノードの CSS 関連情報を dict で返す。
    属性は meta.ux.rangedStyles[0] が正。paragraphs は参照しない。
    """
    meta_ux = node.get('meta', {}).get('ux', {})
    ranged = meta_ux.get('rangedStyles', [])

    result = {}
    if ranged:
        rs = ranged[0]
        result['fontFamily'] = rs.get('fontFamily', '')
        font_style = rs.get('fontStyle', 'Regular')
        result['fontStyle'] = font_style
        result['fontWeight'] = FONT_WEIGHT_MAP.get(font_style, 400)
        font_size = rs.get('fontSize')
        result['fontSize'] = font_size
        char_spacing = rs.get('charSpacing', 0) or 0
        if font_size and char_spacing:
            result['letterSpacing'] = round(char_spacing / 1000 * font_size, 3)
        else:
            result['letterSpacing'] = 0

        fill_val = rs.get('fill', {})
        if isinstance(fill_val, dict):
            v = fill_val.get('value')
            if isinstance(v, int):
                result['color'] = argb_int_to_hex(v)
            else:
                result['color'] = None
        else:
            result['color'] = None

    text = node.get('text', {})
    result['content'] = text.get('rawText', '')

    return result


# ============================================================
# 座標計算
# ============================================================

def compute_abs_pos(transform_stack, ab_x, ab_y):
    """
    変換スタックの累積 tx/ty からアートボード内絶対座標を計算する。
    abs_x = sum(tx) - artboard.x
    """
    total_tx = sum(t[0] for t in transform_stack)
    total_ty = sum(t[1] for t in transform_stack)
    return total_tx - ab_x, total_ty - ab_y


def fmt_coord(v):
    """座標値を読みやすく整形。"""
    if v is None:
        return '?'
    rv = round(v, 1)
    return str(int(rv)) if rv == int(rv) else str(rv)


# ============================================================
# ノードウォーク
# ============================================================

def walk_nodes(node, ab_x, ab_y, transform_stack=None, parent_abs_x=0, parent_abs_y=0, depth=0):
    """
    ノードツリーを再帰的にウォークし、各ノードの情報リストを返す。
    戻り値: [{'name', 'type', 'abs_x', 'abs_y', 'rel_x', 'rel_y', 'depth', ...}, ...]
    """
    if transform_stack is None:
        transform_stack = []

    t = node.get('transform', {})
    tx = float(t.get('tx', 0)) if t else 0.0
    ty = float(t.get('ty', 0)) if t else 0.0
    cur_stack = transform_stack + [(tx, ty)]

    abs_x, abs_y = compute_abs_pos(cur_stack, ab_x, ab_y)
    rel_x = abs_x - parent_abs_x
    rel_y = abs_y - parent_abs_y

    name = node.get('name', '(unnamed)')
    ntype = node.get('type', 'unknown')

    info = {
        'name': name,
        'type': ntype,
        'abs_x': abs_x,
        'abs_y': abs_y,
        'rel_x': rel_x,
        'rel_y': rel_y,
        'depth': depth,
    }

    w, h = get_node_size(node)
    info['width'] = w
    info['height'] = h

    opacity = get_opacity(node)
    if opacity < 1.0:
        info['opacity'] = opacity

    if ntype == 'text':
        info['text'] = get_text_info(node)

    elif ntype == 'shape':
        shape = node.get('shape', {})
        info['shape_type'] = shape.get('type', 'unknown')
        info['fill'] = get_fill_info(node)
        stroke = get_stroke_info(node)
        if stroke:
            info['stroke'] = stroke
        cr = get_corner_radius(node)
        if cr:
            info['corner_radius'] = cr

    elif ntype == 'group':
        fill = get_fill_info(node)
        if fill.get('type') not in ('none', 'unknown'):
            info['fill'] = fill

    # 子ノードを先に再帰処理（後でグループサイズ逆算に使うため先行収集）
    children_result = []
    for key in ['group', 'artboard']:
        sub = node.get(key, {})
        if isinstance(sub, dict):
            for child in sub.get('children', []):
                children_result.extend(
                    walk_nodes(child, ab_x, ab_y, cur_stack, abs_x, abs_y, depth + 1)
                )

    # グループでサイズ不明の場合、子孫のバウンディングボックスから計算
    if ntype == 'group' and info.get('width') is None:
        cw, ch = compute_group_bbox(children_result)
        if cw is not None:
            info['width'] = cw
            info['height'] = ch
            info['size_computed'] = True

    return [info] + children_result


# ============================================================
# 出力フォーマット
# ============================================================

def fmt_node_md(info, indent='  '):
    """ノード情報を Markdown ブロックとして返す。"""
    depth = info['depth']
    pad = indent * depth
    ntype = info['type']
    shape_type = info.get('shape_type', '')

    # 見出し
    type_label = ntype
    if shape_type:
        type_label = f'{ntype}/{shape_type}'
    lines = [f"{pad}### [{type_label}] {info['name']}"]

    # 座標・サイズ
    ax = fmt_coord(info['abs_x'])
    ay = fmt_coord(info['abs_y'])
    rx = fmt_coord(info['rel_x'])
    ry = fmt_coord(info['rel_y'])
    lines.append(f"{pad}- **位置(絶対)**: ({ax}, {ay})  |  **親からの相対**: ({rx}, {ry})")
    size_str = fmt_size(info.get('width'), info.get('height'))
    if info.get('size_computed'):
        size_str += '（子要素から算出）'
    lines.append(f"{pad}- **サイズ**: {size_str}")

    if 'opacity' in info:
        lines.append(f"{pad}- **不透明度**: {round(info['opacity'] * 100)}%")

    # テキスト
    if ntype == 'text' and 'text' in info:
        t = info['text']
        fs = t.get('fontSize', '?')
        fw = t.get('fontWeight', 400)
        ff = t.get('fontFamily', '')
        ls = t.get('letterSpacing', 0)
        color = t.get('color', '')
        content = t.get('content', '')
        lines.append(f"{pad}- **font**: {fs}px / weight {fw} / {ff}")
        if ls:
            lines.append(f"{pad}- **letter-spacing**: {ls}px")
        if color:
            lines.append(f"{pad}- **color**: `{color}`")
        if content:
            preview = content[:80].replace('\n', '↵')
            lines.append(f"{pad}- **テキスト**: 「{preview}」")

    # シェイプ
    if ntype == 'shape':
        fill = info.get('fill', {})
        ftype = fill.get('type', 'none')
        if ftype == 'solid':
            lines.append(f"{pad}- **塗り**: `{fill.get('hex', '')}`")
        elif ftype == 'image':
            uid = fill.get('uid', '')
            ow = fill.get('orig_w', '')
            oh = fill.get('orig_h', '')
            lines.append(f"{pad}- **画像 UID**: `{uid}` (元サイズ: {ow}×{oh})")
        elif ftype == 'gradient':
            lines.append(f"{pad}- **塗り**: グラデーション")
        elif ftype not in ('none', 'unknown'):
            lines.append(f"{pad}- **塗り**: {ftype}")

        stroke = info.get('stroke')
        if stroke:
            sw = stroke.get('width', '')
            sc = stroke.get('hex', '')
            lines.append(f"{pad}- **ストローク**: {sc} / {sw}px")

        cr = info.get('corner_radius')
        if cr:
            # cr はすでに px 付き文字列（例: '20' または '0px 20px 20px 0px'）
            if 'px' in cr:
                lines.append(f"{pad}- **角丸**: {cr}")
            else:
                lines.append(f"{pad}- **角丸**: {cr}px")

    # グループ
    if ntype == 'group':
        fill = info.get('fill')
        if fill and fill.get('type') not in ('none', 'unknown'):
            if fill.get('type') == 'solid':
                lines.append(f"{pad}- **塗り**: `{fill.get('hex', '')}`")

    return '\n'.join(lines)


# ============================================================
# モジュール公開 API（verify_dom.py 等から import して使う）
# ============================================================

def get_nodes_for_artboard(data, artboard_name):
    """
    指定アートボード名（部分一致）の全ノードリストとアートボード情報を返す。

    戻り値:
        nodes: list[dict]  walk_nodes() の出力をフラットに並べたもの
        ab_info: dict      アートボードのメタ情報（name, width, height, x, y）

    見つからなければ ValueError を送出。
    """
    ab_map = get_artboard_map(data)
    ab_nodes = get_artboard_nodes(data)

    target_uuid = None
    target_info = None
    for uuid, info in ab_map.items():
        if artboard_name in info.get('name', '') or info.get('name', '') == artboard_name:
            target_uuid = uuid
            target_info = info
            break

    if target_uuid is None:
        raise ValueError(f"アートボード '{artboard_name}' が見つかりません")

    ab_node = ab_nodes.get(target_uuid)
    if ab_node is None:
        raise ValueError(f"アートボードノードが見つかりません (uuid: {target_uuid})")

    ab_x = target_info.get('x', 0)
    ab_y = target_info.get('y', 0)

    artboard_children = ab_node.get('artboard', {}).get('children', [])
    all_nodes = []
    for child in artboard_children:
        all_nodes.extend(
            walk_nodes(child, ab_x, ab_y, transform_stack=[], parent_abs_x=0, parent_abs_y=0, depth=0)
        )

    return all_nodes, target_info


# ============================================================
# CLI コマンド実装
# ============================================================

def cmd_list(data):
    """--list: 全アートボード一覧を表示。"""
    ab_map = get_artboard_map(data)
    if not ab_map:
        print("アートボードが見つかりませんでした。")
        return

    print("# アートボード一覧\n")
    for uuid, info in ab_map.items():
        name = info.get('name', '(unnamed)')
        w = info.get('width', '?')
        h = info.get('height', '?')
        print(f"- **{name}**  ({w} × {h})  [id: {uuid}]")


def cmd_spec(data, artboard_name):
    """--spec: 指定アートボードの全ノードを Markdown 仕様書として出力。"""
    ab_map = get_artboard_map(data)
    ab_nodes = get_artboard_nodes(data)

    # 名前でアートボードを検索（部分一致）
    target_uuid = None
    target_info = None
    for uuid, info in ab_map.items():
        if artboard_name in info.get('name', '') or info.get('name', '') == artboard_name:
            target_uuid = uuid
            target_info = info
            break

    if target_uuid is None:
        print(f"エラー: アートボード '{artboard_name}' が見つかりません。", file=sys.stderr)
        print("利用可能なアートボード:", file=sys.stderr)
        for uuid, info in ab_map.items():
            print(f"  - {info.get('name', uuid)}", file=sys.stderr)
        sys.exit(1)

    ab_x = target_info.get('x', 0)
    ab_y = target_info.get('y', 0)
    ab_w = target_info.get('width', '?')
    ab_h = target_info.get('height', '?')
    ab_name = target_info.get('name', '')

    print(f"# アートボード仕様書: {ab_name}")
    print(f"サイズ: {ab_w} × {ab_h}  |  原点(グローバル): ({ab_x}, {ab_y})\n")

    ab_node = ab_nodes.get(target_uuid)
    if ab_node is None:
        print(f"エラー: アートボードノードが見つかりません (uuid: {target_uuid})", file=sys.stderr)
        sys.exit(1)

    # アートボード直下の children をウォーク
    artboard_children = ab_node.get('artboard', {}).get('children', [])
    for child in artboard_children:
        nodes = walk_nodes(child, ab_x, ab_y, transform_stack=[], parent_abs_x=0, parent_abs_y=0, depth=0)
        for n in nodes:
            print(fmt_node_md(n))
            print()


def cmd_node(data, node_name):
    """--node: 名前で部分一致検索してノード詳細を出力。"""
    ab_map = get_artboard_map(data)
    ab_nodes = get_artboard_nodes(data)

    found = []

    for uuid, ab_info in ab_map.items():
        ab_x = ab_info.get('x', 0)
        ab_y = ab_info.get('y', 0)
        ab_name = ab_info.get('name', uuid)

        ab_node = ab_nodes.get(uuid)
        if not ab_node:
            continue

        artboard_children = ab_node.get('artboard', {}).get('children', [])
        for child in artboard_children:
            nodes = walk_nodes(child, ab_x, ab_y)
            for n in nodes:
                if node_name.lower() in n['name'].lower():
                    found.append((ab_name, n))

    if not found:
        print(f"'{node_name}' に一致するノードが見つかりませんでした。")
        return

    print(f"# 検索結果: '{node_name}' ({len(found)} 件)\n")
    for ab_name, n in found:
        print(f"**アートボード**: {ab_name}")
        print(fmt_node_md(n))
        print()


# ============================================================
# エントリポイント
# ============================================================

def main():
    parser = argparse.ArgumentParser(
        description='Adobe XD AGC ファイルから CSS 仕様書を生成する'
    )
    parser.add_argument(
        '--agc', default=DEFAULT_AGC,
        help=f'AGC ファイルパス (デフォルト: {DEFAULT_AGC})'
    )
    parser.add_argument(
        '--list', action='store_true',
        help='全アートボード一覧を表示'
    )
    parser.add_argument(
        '--spec', metavar='アートボード名',
        help='指定アートボードの全ノードを仕様書として出力'
    )
    parser.add_argument(
        '--node', metavar='ノード名',
        help='名前で部分一致検索してノード詳細を出力'
    )

    args = parser.parse_args()

    if not args.list and not args.spec and not args.node:
        parser.print_help()
        sys.exit(0)

    try:
        data = load_agc(args.agc)
    except Exception as e:
        print(f"エラー: {e}", file=sys.stderr)
        sys.exit(1)

    if args.list:
        cmd_list(data)

    if args.spec:
        cmd_spec(data, args.spec)

    if args.node:
        cmd_node(data, args.node)


if __name__ == '__main__':
    main()
