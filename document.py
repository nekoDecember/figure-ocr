"""Portable document blocks for citation, indexing and rendering."""
import csv
import io
import re
from pathlib import Path


def table(rows):
    def line(row):
        return '| ' + ' | '.join(str(x).replace('|', r'\|').replace('\n',' ') for x in row) + ' |'
    if not rows:
        return ''
    return '\n'.join([line(rows[0]), line(['---'] * len(rows[0])), *map(line, rows[1:])])


def axis_label(axis, fallback):
    if isinstance(axis,dict):
        label=axis.get('label') or axis.get('name') or fallback
        unit=axis.get('unit')
        return f'{label}（{unit}）' if unit else label
    return axis if isinstance(axis,str) and axis else fallback


NUMBER = re.compile(r'(?<![A-Za-z0-9.,+−-])([+−-]?\d+(?:[.,]\d+)*)[ \t]*([A-Za-zµμ%℃°]+)(?![A-Za-z0-9])')


def conflicts(ocr, seen):
    """Only compare unmatched readings with an unambiguous counterpart."""
    def values(text):
        result = {}
        for value, unit in NUMBER.findall(text):
            unit = unit.replace('μ','µ').replace('℃','°C')
            value = value.replace('−','-').lstrip('+')
            # A single comma before one or two digits is a decimal separator.
            key = re.sub(r'^(-?\d+),(\d{1,2})$', r'\1.\2', value)
            if '.' in key:
                key = key.rstrip('0').rstrip('.')
            result.setdefault(unit, {})[key] = value
        return result

    def candidates(readings, other):
        groups = {}
        for key in readings.keys() - other.keys():
            value = readings[key]
            groups.setdefault(len(value.lstrip('-')), []).append(value)
        return groups

    local, vision = values(ocr), values(seen)
    found = []
    for unit in sorted(local.keys() & vision.keys()):
        left = candidates(local[unit], vision[unit])
        right = candidates(vision[unit], local[unit])
        for width in sorted(left.keys() & right.keys()):
            if len(left[width]) != 1 or len(right[width]) != 1:
                continue
            a, b = left[width][0], right[width][0]
            if sum(i!=j for i,j in zip(a.lstrip('-'), b.lstrip('-'))) <= 2:
                found.append(f'文字認識は「{a}{unit}」、画像解析は「{b}{unit}」と読み取りました。原図を確認してください。')
    return found


def valid_value(value):
    return type(value) in (int,float) or isinstance(value,str) and bool(value.strip())


def printed_texts(analysis):
    texts = analysis.get('texts')
    return [str(t).strip() for t in texts if valid_value(t)] if isinstance(texts,list) else []


def cell(value):
    if isinstance(value,dict):
        return '、'.join(f'{k} {v}' for k,v in value.items())
    return value if value is not None else '不明'


def visual(f):
    a = f.get('analysis') or {}
    kind = str(a.get('type') or f['kind']).lower()
    if 'chart' in kind or 'plot' in kind:
        kind = 'chart'
    elif kind not in ('diagram', 'table', 'page', 'picture'):
        kind = f['kind']
    warnings = a.get('warnings') or []
    warnings = list(map(str,warnings)) if isinstance(warnings,list) else [str(warnings)]
    if not a:
        warnings.append('画像解析に失敗しました。' if f.get('error') else '画像の内容は未解析です。')
    parts = [str(x) for x in (a.get('title'), a.get('description')) if x]
    rows = a.get('rows')
    if isinstance(rows,list) and rows and isinstance(rows[0],list) and rows[0]:
        width = len(rows[0])
        parts.append(table([[cell(v) for v in row] + ['不明']*(width-len(row))
                            for row in rows if isinstance(row,list) and row]))
    points = []
    series = a.get('series')
    for group in series if isinstance(series,list) else []:
        if not isinstance(group,dict) or not isinstance(group.get('points'),list):
            continue
        for point in group['points']:
            if not isinstance(point,dict):
                continue
            source = {'printed':'明記','estimated':'推定','cached':'Office保存値'}.get(str(point.get('source')),'不明')
            points.append([group.get('name') or '名称なし', cell(point.get('x')), cell(point.get('y')), source])
    if points:
        parts.append(table([['系列', axis_label(a.get('x_axis'),'X'), axis_label(a.get('y_axis'),'Y'),'値の根拠'], *points]))
    sizes = []
    measurements = a.get('measurements')
    for m in measurements if isinstance(measurements,list) else []:
        if not isinstance(m,dict) or not valid_value(m.get('target')) or not valid_value(m.get('value')):
            continue
        unit = m.get('unit') if isinstance(m.get('unit'),str) else ''
        basis = m.get('basis') if valid_value(m.get('basis')) else '不明'
        sizes.append([m['target'], f"約{m['value']} {unit}".strip(), basis])
    if sizes:
        parts.append(table([['測定対象','推定値','推定の根拠'], *sizes]))
    texts = printed_texts(a)
    if texts:
        parts.append('画像内の文字: ' + ' ／ '.join(texts))
    edges = a.get('edges')
    for edge in edges if isinstance(edges,list) else []:
        if isinstance(edge,dict) and edge.get('from') and edge.get('to'):
            parts.append(f"{edge['from']} → {edge['to']} {edge.get('label') or ''}".strip())
    parts.extend('※ '+w for w in warnings)
    return kind, '\n\n'.join(parts), warnings


def build(report):
    doc = report['document']
    blocks, stack = [], []
    doc['title'] = Path(doc['filename']).stem
    doc['page_count'] = len(report['pages']) or None

    def add(kind, content, page=None, extraction='native', level=None, **extra):
        if level:
            while stack and stack[-1]['level'] >= level:
                stack.pop()
            if not stack and not any(b['type']=='heading' for b in blocks):
                doc['title'] = content
        block = dict(id=f'b{len(blocks)+1:05}', type=kind, content=content,
                     parent=stack[-1]['id'] if stack else None, page=page,
                     extraction=extraction, level=level, bbox=None, data=None, warnings=[])
        block.update(extra)
        blocks.append(block)
        if level:
            stack.append(block)

    def paragraphs(text, page=None, method='native', markdown=False):
        if markdown:
            text = re.sub(r'!\[([^\]]*)\]\([^)]*\)',r'\1',text)
            text = re.sub(r'<img\b[^>]*>', '', text, flags=re.I)
        lines = text.splitlines()
        i = 0
        pending = []
        def flush():
            if pending:
                add('paragraph', '\n'.join(pending), page, method)
                pending.clear()
        while i < len(lines):
            line = lines[i]
            i += 1
            heading = re.match(r'^(#{1,6})\s+(.+)',line) if markdown else None
            if markdown and line.startswith(('```','~~~')):
                flush()
                start = i-1
                while i < len(lines):
                    i += 1
                    if lines[i-1].startswith(line[:3]):
                        break
                add('code','\n'.join(lines[start:i]),page,method)
            elif heading:
                flush()
                add('heading',heading[2],page,method,level=len(heading[1]))
            elif markdown and '|' in line and i<len(lines) and re.fullmatch(r'[| :\t-]+',lines[i]) and '---' in lines[i]:
                flush()
                start = i-1
                i += 1
                while i<len(lines) and '|' in lines[i]:
                    i += 1
                rows = [[v.strip() for v in re.split(r'(?<!\\)\|',row.strip().strip('|'))]
                        for row in [line,*lines[start+2:i]]]
                add('table','\n'.join(lines[start:i]),page,method,data={'rows':rows})
            elif line.strip():
                pending.append(line)
            else:
                flush()
        flush()

    if doc['format']=='csv':
        rows = list(csv.reader(io.StringIO(report['body'])))
        add('table',table(rows),data={'rows':rows})
    else:
        paragraphs(report['body'],markdown=doc['format']!='txt')
    # Office text and rendered pages do not share a reliable heading map.
    stack.clear()
    for chart in report.get('charts',[]):
        _, content, warnings = visual({'analysis':chart,'kind':'chart'})
        add('chart',content,extraction='native',data=chart,warnings=warnings)
    for page in report['pages']:
        n = page['page']
        native = report.get('native_blocks',{}).get(str(n),[])
        if not native and (not report['body'] or page['ocr']):
            start=len(blocks)
            paragraphs(page['text'],n,'ocr' if page['ocr'] else 'native')
            if page.get('quality'):
                for block in blocks[start:]:
                    block['quality']=page['quality']
        ordered = [(b['bbox'][1]/b['size'][1], 'native', b) for b in native]
        ordered.extend((f['box'][1]/page['image_size'][1], 'figure', f)
                       for f in report['figures'] if f['page']==n)
        for _, source, f in sorted(ordered,key=lambda item:item[0]):
            if source=='native':
                add('table' if 'rows' in f else 'paragraph',f['content'],n,
                    bbox=f['bbox'],page_size=f['size'],unit='pt',
                    data={'rows':f['rows']} if 'rows' in f else None)
                continue
            kind, content, warnings = visual(f)
            if page['ocr'] and f.get('analysis'):
                found = conflicts(page['text'],'\n'.join(printed_texts(f['analysis'])))
                warnings = warnings + found
                content = '\n\n'.join([content, *('※ '+w for w in found)])
            add(kind,content,n,'vision_llm' if f.get('analysis') else 'layout',
                bbox=f['box'], unit='px', image_size=page['image_size'], data=f.get('analysis'),
                warnings=warnings, asset=f['path'])
    return dict(ocr_pages=[dict(page=p['page'],**p['quality']) for p in report['pages'] if p.get('quality')],
                schema_version='1.1', document=doc, blocks=blocks, warnings=report['warnings'],
                mode=report['mode'],model=report['model'],seconds=report['seconds'])


def render(doc, plain=False, assets=False):
    lines = []
    previous = None
    for b in doc['blocks']:
        if not plain and b['page'] and previous != b['page']:
            lines.append(f"## {b['page']}ページ")
        previous = b['page']
        content = b['content']
        if b['level'] and not plain:
            content = '#' * b['level'] + ' ' + content
        if 'asset' in b:
            if assets:
                lines.append(f"![{b['type']}]({b['asset']})")
            if b['extraction']=='vision_llm':
                content = '【画像のAI解析】\n' + content
        if plain:
            content = re.sub(r'^\|[ |:-]+\|$', '', content, flags=re.M)
            content = re.sub(r'!?\[([^\]]*)\]\([^)]*\)',r'\1',content)
            content = content.replace('**','').replace('```','').replace('|','\t')
        lines.append(content)
    return '\n\n'.join(lines)
