"""Offline HTTP contract test for the LiteLLM integration."""
import json
import time
import tempfile
from pathlib import Path
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
import app
from sample import sample


def mock(url,headers,timeout,json):
    assert url=='http://test.invalid/v1/chat/completions'
    assert json['messages'][0]['content'][1]['image_url']['url'].startswith('data:image/png;base64,')
    return httpx.Response(200,request=httpx.Request('POST',url),
        json={'choices':[{'message':{'content':'{"description":"mock","type":"chart","series":[{"name":"A","points":[{"x":1,"y":2,"source":"estimated"}]}]}'}}],'usage':{'total_tokens':123}})


def wait(client,id):
    for i in range(180):
        state=client.get('/jobs/'+id).json()['state']
        assert state!='failed'
        if state=='done':
            return client.get('/results/'+id+'?preview=true').json()
        time.sleep(.5)
    raise TimeoutError()


with tempfile.TemporaryDirectory() as tmp, patch.object(app.p,'ROOT',Path(tmp)), \
     patch.object(app.p,'URL','http://test.invalid/v1'),patch.object(httpx,'post',side_effect=mock) as post, \
     patch.object(app,'API_KEY',b'test-key'), TestClient(app.app) as client:
    assert client.get('/healthz').status_code==200
    for path in ['/','/docs','/jobs','/results/a','/sample.pdf']:
        assert client.get(path).status_code==401
    assert client.post('/v1/ocr',headers={'X-API-Key':'bad'}).status_code==401
    assert client.get('/',auth=('ocr','test-key')).status_code==200
    assert client.get('/jobs',headers={'Authorization':'Bearer test-key'}).status_code==200
    client.headers['X-API-Key']='test-key'
    files={'file':('test.pdf',sample())}
    id=client.post('/parse',files=files).json()['id']
    result=wait(client,id)
    structured=client.get('/results/'+id+'?output=json&preview=true').json()
    assert structured['blocks'][0]['unit']=='pt'
    assert any(b['type']=='chart' for b in structured['blocks'])
    assert result['figures'][0]['usage']['total_tokens']==123
    assert not list((Path(tmp)/id).glob('original.*'))
    rerun=client.post('/reanalyze',params={'id':id}).json()['id']
    assert wait(client,rerun)['figures'][0]['analysis']['description']=='mock'
    assert client.get('/results/'+rerun+'/download').status_code==200
    assert client.get('/jobs/'+rerun).status_code==404
    res=client.post('/v1/ocr',files=files)
    assert '推定' in res.text and 'mock' in res.text and 'base64' not in res.text
    assert not (Path(tmp)/res.headers['x-job-id']).exists()
    assert client.get('/results/'+id+'/markdown').text==res.text
    assert client.get('/jobs/'+id).status_code==404
    assert post.call_count==3 and not list(Path(tmp).glob('*.json'))
    md=client.post('/parse',files={'file':('a.md',b'# test')}).json()['id']
    wait(client,md)
    assert client.get('/results/'+md).json()['body']=='# test'
    assert client.get('/jobs/'+md).status_code==404
    res=client.post('/v1/ocr',files={'file':('new.txt','日本語の本文'.encode())})
    assert res.status_code==200 and res.text=='日本語の本文'
    assert res.headers['content-type'].startswith('text/markdown')
    import hashlib, io, zipfile
    source=b'# A\n## B\nBody\n\n| X | Y |\n|---|---|\n| 1 | 2 |'
    upload={'file':('a.md',source)}
    doc=client.post('/v1/ocr',files=upload,data={'output':'json'}).json()
    assert doc['document']['id']=='sha256:'+hashlib.sha256(source).hexdigest()
    assert doc['blocks'][2]['parent']=='b00002' and doc['blocks'][3]['data']['rows'][1]==['1','2']
    assert client.post('/v1/ocr',files=upload,data={'output':'text'}).text.startswith('A')
    archive=client.post('/v1/ocr',files=files,data={'output':'zip'})
    with zipfile.ZipFile(io.BytesIO(archive.content)) as z:
        obj=json.loads(z.read('content.json'))
        fig=next(b for b in obj['blocks'] if b['extraction']=='vision_llm')
        assert fig['page']==1 and fig['bbox'] and fig['asset'] in z.namelist()
        assert b'figures/' in z.read('content.md')
    process=app.process
    with patch.object(app,'process',side_effect=lambda job: (time.sleep(1.2),process(job))):
        res=client.post('/v1/ocr',files={'file':('slow.txt',b'slow')},data={'timeout':1})
        assert res.status_code==202 and client.get(res.json()['markdown_url']).status_code==409
    slow=res.json()['id']
    wait(client,slow)
    app.db('update jobs set expires=0')
    app.expire()
    assert client.get('/jobs').json()['jobs']==[]
    assert not list(Path(tmp).glob('*/original.*'))
    print('API OK')

from charts import extract_charts
from document import visual

xml = b"""<c:chartSpace xmlns:c="urn:charts"><c:ser>
<c:tx><c:v>Sales</c:v></c:tx>
<c:cat><c:strRef><c:strCache><c:pt idx="2"><c:v>Q3</c:v></c:pt></c:strCache></c:strRef></c:cat>
<c:val><c:numRef><c:f>Sheet1!B2:B4</c:f><c:numCache>
<c:pt idx="0"><c:v>0</c:v></c:pt><c:pt idx="2"><c:v>-123.45</c:v></c:pt>
</c:numCache></c:numRef></c:val></c:ser></c:chartSpace>"""
with tempfile.TemporaryDirectory() as tmp:
    for ext, root in [('pptx','ppt'),('xlsx','xl'),('docx','word')]:
        path=Path(tmp)/('fixture.'+ext)
        with zipfile.ZipFile(path,'w') as z:
            z.writestr(root+'/charts/chart1.xml',xml)
        chart,=extract_charts(path,[])
        series=chart['series'][0]
        assert series['formula']=='Sheet1!B2:B4'
        assert series['points'][0]['y']=='0'
        assert series['points'][1]==dict(index=2,x='Q3',y='-123.45',source='cached')
        assert 'Office保存値' in visual(dict(analysis=chart,kind='chart'))[1]
print('Charts OK')

import pymupdf as pdf
with pdf.open() as doc:
    page=doc.new_page()
    for i in range(4):
        page.draw_line((50,50+i*40),(350,50+i*40))
        page.draw_line((50+i*100,50),(50+i*100,170))
    for i in range(3):
        for j in range(3):
            page.insert_text((60+j*100,70+i*40),f'cell-{i}-{j}')
    blocks=app.p.native_blocks(doc[0],'standard')
    assert any(b.get('rows') and b['rows'][2][1]=='cell-2-1' for b in blocks)
print('PDF table OK')

# Single-frame JPEG readers may not expose n_frames.
from PIL import Image
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / 'single.jpg'
    Image.new('RGB', (90, 60), 'white').save(path)
    page, = app.p.pages(path, 'standard', {})
    assert page[1].size == (90, 60) and page[2]
print('JPEG OK')

from document import conflicts
assert len(conflicts('5.99kV WD 4.3mm FOV:25.6x19.2um','5.00 kV\nWD 4.3 mm'))==1
assert conflicts('10 kg 20 kg','10 kg 30 mm')==[]
_, content, _ = visual(dict(kind='chart',analysis=dict(
    description='d',texts=['5.00 kV'],rows=[['点','A','根拠'],['S1',70,'推定']],
    measurements=[dict(target='粒子',value=1.7,unit='µm',basis='1 µm = 50 px'),dict(target='x')],
    series=[dict(name='s',points=[dict(x={'A':20,'B':10},y=70,source='estimated')])])))
assert '約1.7 µm' in content and '5.00 kV' in content and '| S1 | 70 | 推定 |' in content
assert 'A 20、B 10' in content and '{' not in content
visual(dict(kind='chart',analysis=dict(description='d',texts='bad',measurements='bad',rows='bad')))
report=dict(document=dict(filename='a.jpg',format='jpg'),body='',warnings=[],mode='standard',model='m',seconds={},
    pages=[dict(page=1,text='5.99kV',ocr=True,quality=None,image_size=[90,60])],
    figures=[dict(page=1,kind='picture',box=[0,0,90,60],path='p.png',analysis=dict(description='d',texts=['5.00 kV']))])
import document
assert any('5.99kV' in w for b in document.build(report)['blocks'] for w in b['warnings'])
print('Evidence OK')

assert not conflicts('10\nSample', '20\nSample')
assert not conflicts('10 mm', '11 mm 12 mm')
assert len(conflicts('10 mm 100 mm', '11 mm 101 mm')) == 2
assert not conflicts('5.00 kV 1.0 μm', '5,00 kV 1 µm')
assert len(conflicts('温度−5℃', '温度5 °C')) == 1
assert len(conflicts('電圧5.99kV', '電圧5.00kV')) == 1
_, content, _ = visual(dict(kind='chart', analysis=dict(
    texts=[None, {}, 0, False], rows=[['点','A','B'], None, ['S1', 0], ['S2', None, 5]],
    measurements=[dict(target='x', value=[]), dict(target='y', value=0, basis={})],
    series=[dict(points=[dict(x=0, y=1, source=[])])])))
assert '| S1 | 0 | 不明 |' in content and '| S2 | 不明 | 5 |' in content
assert '画像内の文字: 0' in content and '| y | 約0 | 不明 |' in content
assert all(bad not in content for bad in ('None', '{}', 'False', '[]'))
from terra_check import compare
diff = compare([['点','CaO','SiO₂ (%)','Al₂O₃'], ['S1','10%',69,20]],
               {'S1':[70,20,10], 'S2':[20,65,15]})
assert [v['delta'] for v in diff['S1'].values()] == [-1,0,0]
assert all(v['delta'] is None for v in diff['S2'].values())
print('Extraction and comparison OK')

# Five percent of the short side, clipped to the page edges.
import numpy as np
with patch.object(app.p, 'session') as session:
    session.return_value.run.return_value = (
        np.array([[6]]), np.array([[[8,128,632,512]]]), np.array([[.9]]))
    assert app.p.detect(Image.new('RGB',(640,1280))) == [('picture',(0,224,640,1056))]
print('Crop OK')
