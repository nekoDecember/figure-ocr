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
        json={'choices':[{'message':{'content':'{"description":"mock"}'}}],'usage':{'total_tokens':123}})


def wait(client,id):
    for i in range(180):
        state=client.get('/jobs/'+id).json()['state']
        assert state!='failed'
        if state=='done':
            return client.get('/results/'+id).json()
        time.sleep(.5)
    raise TimeoutError()


with tempfile.TemporaryDirectory() as tmp, patch.object(app.p,'ROOT',Path(tmp)), \
     patch.object(app.p,'URL','http://test.invalid/v1'),patch.object(httpx,'post',side_effect=mock) as post, \
     TestClient(app.app) as client:
    files={'file':('test.pdf',sample())}
    id=client.post('/parse',files=files).json()['id']
    result=wait(client,id)
    assert result['figures'][0]['usage']['total_tokens']==123
    assert client.post('/parse',files=files).json()['id']==id
    assert post.call_count==1
    rerun=client.post('/reanalyze',params={'id':id}).json()['id']
    assert wait(client,rerun)['figures'][0]['analysis']['description']=='mock'
    assert post.call_count==2
    md=client.post('/parse',files={'file':('a.md','# 見出し'.encode())}).json()['id']
    assert wait(client,md)['body']=='# 見出し' and post.call_count==2
    res=client.post('/v1/ocr',files=files,data={'output':'markdown'})
    assert res.headers['x-job-id']==id and res.text==client.get(f'/results/{id}/markdown').text
    assert 'mock' in res.text and f'/results/{id}/figures/' in res.text
    assert post.call_count==2
    res=client.post('/v1/ocr',files={'file':('new.txt','日本語の本文'.encode())})
    assert res.status_code==200 and res.text=='日本語の本文'
    assert res.headers['content-type'].startswith('text/markdown')
    with patch.object(app,'process',side_effect=lambda job: time.sleep(2)):
        res=client.post('/v1/ocr',files={'file':('slow.txt',b'slow')},data={'timeout':1})
        assert res.status_code==202 and client.get(res.json()['markdown_url']).status_code==409
    print('API OK')
