"""Read stored OOXML chart data without opening linked workbooks."""
import re
import zipfile
import xml.etree.ElementTree as ET


def values(node):
    if node is None:
        return {}
    result = {}
    for point in node.findall('.//{*}pt'):
        idx = point.get('idx','')
        if idx.isdecimal() and len(idx)<10:
            result[int(idx)] = point.findtext('{*}v')
    return result


def parse_chart(root):
    title = ''.join(n.text or '' for n in root.findall('.//{*}title//{*}t'))
    groups = []
    for s in root.findall('.//{*}ser'):
        name = s.findtext('{*}tx/{*}v') or values(s.find('{*}tx')).get(0)
        xs = values(s.find('{*}cat')) or values(s.find('{*}xVal'))
        ys = values(s.find('{*}val')) or values(s.find('{*}yVal'))
        if not ys:
            continue
        points = [dict(index=i,x=xs.get(i),y=y,source='cached' if y is not None else 'unknown')
                  for i,y in sorted(ys.items())]
        groups.append(dict(name=name, points=points,
                           formula=s.findtext('{*}val//{*}f') or s.findtext('{*}yVal//{*}f')))
    return dict(type='chart',title=title,series=groups)


def extract_charts(path, warnings):
    if path.suffix not in ('.pptx','.xlsx','.docx') or not zipfile.is_zipfile(path):
        return []
    charts = []
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            if not re.fullmatch(r'(ppt|xl|word)/charts/chart[0-9]+\.xml',info.filename):
                continue
            try:
                if info.file_size > 8*1024*1024:
                    raise ValueError()
                raw = archive.read(info)
                if b'<!DOCTYPE' in raw:
                    raise ValueError()
                chart = parse_chart(ET.fromstring(raw))
                if not chart['series']:
                    raise ValueError()
                chart['part'] = info.filename
                charts.append(chart)
            except (ValueError, ET.ParseError, KeyError, zipfile.BadZipFile):
                warnings.append(f'{info.filename} の保存値を取得できませんでした。')
    return charts
