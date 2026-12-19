"""Local OCR with bounded retries and word-level confidence estimates."""
import csv
import io
import subprocess
import tempfile
from pathlib import Path
from PIL import Image, ImageOps


def read_image(image, psm):
    with tempfile.TemporaryDirectory() as tmp:
        prefix = Path(tmp) / 'read'
        data = io.BytesIO()
        image.save(data, format='PNG')
        subprocess.run(['tesseract', 'stdin', str(prefix), '-l', 'jpn+eng',
                        '--psm', str(psm), 'txt', 'tsv'], input=data.getvalue(),
                       capture_output=True, check=True, timeout=90)
        text = prefix.with_suffix('.txt').read_text().strip()
        with prefix.with_suffix('.tsv').open() as stream:
            words = [(float(w['conf']), len(w['text'])) for w in
                     csv.DictReader(stream, delimiter='\t', quoting=csv.QUOTE_NONE)
                     if w['level']=='5' and w['text']]
        count = sum(n for _, n in words)
        score = sum(c*n for c,n in words)/max(count,1)
        return text, round(score,1), count


def recognize(image, retry=True):
    candidates = []

    def attempt(im, psm, angle=0):
        text, score, count = read_image(im, psm)
        candidates.append((text, score, count, angle))
        return score

    score = attempt(image, 3)
    if retry and (score < 78 or max(image.size)<900):
        gray = ImageOps.autocontrast(image.convert('L'))
        ratio = min(3, 3200/max(gray.size))
        if ratio > 1.15:
            gray = gray.resize(tuple(round(v*ratio) for v in gray.size), Image.Resampling.LANCZOS)
        improved = attempt(gray, 6)
        if max(score, improved)<68 and gray.getextrema()[0]!=gray.getextrema()[1]:
            for angle in (90,270,180):
                if attempt(gray.rotate(angle,expand=True),6,angle)>89:
                    break
    # Discourage short, high-confidence fragments from replacing a whole page.
    longest = max(c[2] for c in candidates)
    def rank(c):
        return c[1] - 25 * max(0, .75-c[2]/max(longest,1))
    text, score, _, angle = max(candidates,key=rank)
    return text, dict(confidence=score, attempts=len(candidates), rotation=angle)
