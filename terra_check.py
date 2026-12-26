"""Run the local /v1/ocr route once per fixture. Only --send enables billing."""
import argparse
import io
import json
import re
import tempfile
import unicodedata
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'data' / 'terra_check'
TERNARY = ROOT.parent / 'ternary-test'
FILES = [TERNARY / 'test.pdf', ROOT.parent / 'sem-test' / 'NCM811.jpg']
AXES = ('SiO2', 'Al2O3', 'CaO')


def compare(rows, truth):
    """Match by sample and column label. Missing or ambiguous values stay null."""
    rows = [r for r in rows if isinstance(r, list) and r] if isinstance(rows, list) else []
    headers = [unicodedata.normalize('NFKC', str(x)) for x in rows[0]] if rows else []
    result = {}
    for name, expected in truth.items():
        matches = [r for r in rows[1:] if any(str(x).strip() == name for x in r)]
        row = matches[0] if len(matches) == 1 else []
        result[name] = {}
        for axis, target in zip(AXES, expected):
            cols = [i for i, h in enumerate(headers) if axis in h]
            raw = row[cols[0]] if len(cols) == 1 and cols[0] < len(row) else None
            number = re.fullmatch(r'([+-]?\d+(?:\.\d+)?)\s*[%％]?', str(raw).strip())
            value = float(number[1]) if number else None
            result[name][axis] = dict(expected=target, actual=value,
                                      delta=None if value is None else round(value-target, 6))
    return result


def check(client, pipeline, path, truth):
    folder = OUT / path.stem
    folder.mkdir(exist_ok=True)
    extract, analyze = pipeline.extract, pipeline.analyze

    def single(*args):
        report = extract(*args)
        if len(report['figures']) != 1:
            raise ValueError('切り抜きが1枚ではないため送信を中止しました。')
        return report

    def once(data, force=False):
        # Keep the reservation even after a timeout or crash.
        (folder / 'attempted').touch(exist_ok=False)
        (folder / 'input.png').write_bytes(data)
        return analyze(data, force)

    with patch.object(pipeline, 'extract', single), patch.object(pipeline, 'analyze', once):
        response = client.post('/v1/ocr', files={'file': (path.name, path.read_bytes())},
                               data={'mode': 'standard', 'output': 'zip', 'timeout': 3600})
    if response.status_code != 200:
        raise SystemExit(f'{path.name} の解析を中止しました（HTTP {response.status_code}）。')
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        for name in ('content.json', 'content.md', 'figures/p001_01.png'):
            dest = folder / name
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes(archive.read(name))
    doc = json.loads((folder / 'content.json').read_bytes())
    figures = [b for b in doc['blocks'] if b['extraction'] == 'vision_llm']
    if len(figures) != 1:
        raise SystemExit(f'{path.name} の画像解析に失敗しました。content.json を確認してください。')
    if path == FILES[0]:
        diff = compare(figures[0]['data'].get('rows'), truth)
        (folder / 'diff.json').write_text(json.dumps(diff, indent=2))
        for sample, readings in diff.items():
            print(sample, *(f"{axis} {v['delta'] if v['delta'] is not None else '不明'}" for axis,v in readings.items()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--send', action='store_true', help='本人の許可を得た後にだけ指定')
    args = parser.parse_args()
    pending = [p for p in FILES if not (OUT / p.stem / 'attempted').exists()]
    print(f'送信予定は最大{len(pending)}回です。', *(p.name for p in pending), flush=True)
    if not args.send or not pending:
        print('送信しません。')
        return
    truth = json.loads((TERNARY / 'truth.json').read_bytes())
    for path in pending:
        path.stat()
    import app
    from fastapi.testclient import TestClient
    if not app.p.URL:
        raise SystemExit('LITELLM_BASE_URL が未設定です。')
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp, patch.object(app.p, 'ROOT', Path(tmp)), \
            TestClient(app.app) as client:
        if app.API_KEY:
            client.headers['X-API-Key'] = app.API_KEY.decode()
        for path in pending:
            check(client, app.p, path, truth)


if __name__ == '__main__':
    main()
