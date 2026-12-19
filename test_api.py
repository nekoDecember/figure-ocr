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
     TestClient(app.app) as client:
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
