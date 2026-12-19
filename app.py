import os
import secrets
import base64
import document
import hashlib
from starlette.background import BackgroundTask
import asyncio
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse, JSONResponse
import json
import sqlite3
import threading
import time
import uuid
import zipfile
import shutil
import traceback
from contextlib import asynccontextmanager,closing
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, UploadFile, Form
from fastapi.responses import FileResponse
import pipeline as p

def db(sql,params=()):
    with closing(sqlite3.connect(p.ROOT/'jobs.sqlite',timeout=15)) as conn:
        conn.execute("pragma secure_delete=on")
        conn.row_factory=sqlite3.Row
        rows=conn.execute(sql,params).fetchall()
        conn.commit()
        return [dict(r) for r in rows]


def lookup(id):
    rows=db('select * from jobs where id=?',(id,))
    if not rows:
        raise HTTPException(404,'ジョブが見つかりません。')
    return rows[0]


def process(job):
    folder=p.ROOT/job['id']
    def update(msg):
        db('update jobs set message=? where id=?',(msg,job['id']))
    if job['parent']:
        original=folder
        r=json.loads((original/'content.json').read_text())
        r['warnings']=r['extraction_warnings']
        r['extraction_warnings']=r['warnings'].copy()
        for f in r['figures']:
            for key in ['analysis','error','cached','usage']:
                f.pop(key,None)
    else:
        r=p.extract(folder/('original'+job['ext']),job['mode'],update)
        with (folder/('original'+job['ext'])).open('rb') as src:
            digest=hashlib.file_digest(src,'sha256').hexdigest()
        r['document']=dict(id='sha256:'+digest,filename=job['name'],format=job['ext'][1:])
        r['extraction_warnings']=r['warnings'].copy()
    r['model']=p.MODEL if p.URL else None
    p.publish(folder,r)
    start=time.monotonic()
    if not p.URL and r['figures']:
        r['warnings'].append('LiteLLM未設定のため、画像の保存まで完了しました。')
    if p.URL:
        for i,f in enumerate(r['figures'],1):
            update(f"画像を解析中（{i}/{len(r['figures'])}）")
            try:
                f['analysis'],f['cached'],f['usage']=p.analyze((folder/f['path']).read_bytes(),bool(job['parent']))
            except Exception as e:
                f['error']=type(e).__name__
                r['warnings'].append(f"{f['path']} の解析に失敗しました（{type(e).__name__}）。")
    r['seconds']['llm']=time.monotonic()-start
    p.publish(folder,r)
    with zipfile.ZipFile(folder/'result.zip','w',zipfile.ZIP_DEFLATED) as z:
        z.write(folder/'document.json','content.json')
        for path in [folder/'content.md',*(folder/'figures').glob('*.png')]:
            z.write(path,path.relative_to(folder))


def discard(id):
    db('delete from jobs where id=?',(id,))
    shutil.rmtree(p.ROOT/id, ignore_errors=True)


def expire():
    for row in db("select id from jobs where expires<=?", (time.time(),)):
        discard(row['id'])


def worker(stop):
    while not stop.is_set():
        expire()
        jobs=db("select * from jobs where state='queued' order by rowid limit 1")
        if not jobs:
            time.sleep(.3)
            continue
        j=jobs[0]
        db("update jobs set state='running',message='抽出中' where id=?",(j['id'],))
        try:
            process(j)
            state,message='done','完了'
        except Exception as e:
            traceback.print_exc()
            state,message='failed','解析に失敗しました（'+type(e).__name__+'）。'
        folder = p.ROOT/j['id']
        for original in folder.glob('original.*'):
            original.unlink(missing_ok=True)
        if state=='failed':
            shutil.rmtree(folder, ignore_errors=True)
        db('update jobs set state=?,message=?,expires=? where id=?',(state,message,time.time()+600,j['id']))


@asynccontextmanager
async def lifespan(app):
    if os.getenv('OCR_BIND_IP','127.0.0.1') != '127.0.0.1' and not API_KEY:
        raise RuntimeError('LAN公開にはOCR_API_KEYを設定してください。')
    db('create table if not exists jobs(id text primary key,name,ext,mode,signature,parent,state,message,expires)')
    if 'expires' not in {c['name'] for c in db('pragma table_info(jobs)')}:
        db('alter table jobs add column expires real')
    db("update jobs set state='queued' where state='running'")
    db("update jobs set expires=? where state in ('done','failed') and expires is null",(time.time(),))
    stop=threading.Event()
    thread=threading.Thread(target=worker,args=(stop,),daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(3)


API_KEY = os.getenv('OCR_API_KEY','').strip().encode()
app=FastAPI(lifespan=lifespan)


def authorized(headers):
    if not API_KEY:
        return True
    token = headers.get('x-api-key','').encode()
    scheme, _, value = headers.get('authorization','').partition(' ')
    if scheme.lower() == 'bearer':
        token = value.encode()
    elif scheme.lower() == 'basic':
        try:
            user, _, token = base64.b64decode(value,validate=True).partition(b':')
        except ValueError:
            return False
        if user != b'ocr':
            return False
    return secrets.compare_digest(token, API_KEY)


@app.get('/healthz',include_in_schema=False)
def health():
    return {'status':'ok'}


@app.middleware('http')
async def no_store(request, call_next):
    if request.url.path != '/healthz' and not authorized(request.headers):
        return JSONResponse({'detail':'APIキーを確認してください。'},status_code=401,
                            headers={'WWW-Authenticate':'Basic realm="Figure OCR"','Cache-Control':'no-store'})
    response=await call_next(request)
    response.headers['Cache-Control']='no-store'
    return response


@app.get('/')
def index():
    return FileResponse('index.html')


@app.get('/jobs')
def history():
    return dict(model=p.MODEL if p.URL else None,jobs=db('select * from jobs order by rowid desc limit 30'))


@app.get('/jobs/{id}')
def status(id:str):
    return lookup(id)


def enqueue(name,ext,mode,signature='',parent='',data=None):
    id=uuid.uuid4().hex
    folder=p.ROOT/id
    folder.mkdir()
    if parent:
        original=p.ROOT/parent
        shutil.copytree(original/'figures',folder/'figures')
        shutil.copyfile(original/'content.json',folder/'content.json')
    if data is not None:
        (folder/('original'+ext)).write_bytes(data)
    db("insert into jobs values(?,?,?,?,?,?,'queued','待機中',null)",(id,name,ext,mode,signature,parent))
    return lookup(id)


@app.post('/parse')
def parse(file:UploadFile,mode:Literal['fast','standard','full']=Form('standard')):
    name=Path(file.filename or '').name
    ext=Path(name).suffix.lower()
    if ext not in p.FORMATS:
        raise HTTPException(400,'この形式には対応していません。')
    data=file.file.read(50*1024*1024+1)
    if not data or len(data)>50*1024*1024:
        raise HTTPException(400,'空のファイルや50 MiBを超えるファイルは解析できません。')
    return enqueue(name,ext,mode,data=data)


@app.post('/reanalyze')
def reanalyze(id:str):
    j=lookup(id)
    if not p.URL or j['state']!='done':
        raise HTTPException(409,'LiteLLMを設定し、解析が完了してから実行してください。')
    return enqueue(j['name'],j['ext'],j['mode'],parent=id)


@app.get('/results/{id}')
def result(id:str, preview:bool=False, output:Literal['legacy','json']='legacy'):
    job=lookup(id)
    path=p.ROOT/id/('document.json' if output=='json' else 'content.json')
    if not path.exists():
        raise HTTPException(409,'抽出中です。')
    cleanup = BackgroundTask(discard,id) if not preview and job['state']=='done' else None
    return FileResponse(path,background=cleanup)


@app.delete('/jobs/{id}',status_code=204)
def remove(id:str):
    if lookup(id)['state'] not in ('done','failed'):
        raise HTTPException(409,'処理中です。')
    discard(id)


@app.get('/results/{id}/download')
def download(id:str):
    if lookup(id)['state']!='done':
        raise HTTPException(409)
    return FileResponse(p.ROOT/id/'result.zip',filename='result.zip',background=BackgroundTask(discard,id))


@app.get('/results/{id}/figures/{name}')
def image(id:str,name:str):
    lookup(id)
    path=p.ROOT/id/'figures'/name
    if not name.endswith('.png') or not path.is_file():
        raise HTTPException(404)
    return FileResponse(path)


@app.get('/sample.pdf')
def example():
    from fastapi import Response
    from sample import sample
    return Response(sample(),media_type='application/pdf',headers={'Content-Disposition':'attachment; filename=sample.pdf'})


class MarkdownResponse(PlainTextResponse):
    media_type = 'text/markdown'


@app.get('/results/{id}/markdown', response_class=MarkdownResponse)
def markdown(id: str):
    return deliver(id, "markdown")


@app.get("/results/{id}/text", response_class=PlainTextResponse)
def plain(id: str):
    return deliver(id, "text")


def deliver(id, output):
    """完了したジョブのMarkdownを取得します。"""
    job = lookup(id)
    headers = {'X-Job-Id': id}
    if job['state'] == 'failed':
        discard(id)
        raise HTTPException(422, job['message'], headers=headers)
    if job['state'] != 'done':
        raise HTTPException(409, job['message'], headers=headers)
    folder = p.ROOT / id
    doc = json.loads((folder / 'document.json').read_text())
    headers['X-Warning-Count'] = str(len(doc['warnings']))
    if output == 'zip':
        return FileResponse(folder/'result.zip',filename='result.zip',headers=headers,
                            background=BackgroundTask(discard,id))
    if output == 'json':
        response=JSONResponse(doc,headers=headers)
    elif output == 'text':
        response=PlainTextResponse(document.render(doc,plain=True),headers=headers)
    else:
        response=MarkdownResponse(document.render(doc),headers=headers)
    discard(id)
    return response


@app.post('/v1/ocr', response_class=MarkdownResponse,
          responses={200:{'content':{'application/json':{},'text/plain':{},'application/zip':{}}},202: {'description': '処理中。Locationから進捗を取得できます。'}})
async def ocr(file: UploadFile, mode: Literal['fast', 'standard', 'full'] = Form('standard'),
              output: Literal['markdown','json','text','zip'] = Form('markdown'),
              timeout: int = Form(300, ge=1, le=3600)):
    """Markdown、構造化JSON、テキスト、ZIPから出力を選択します。"""
    job = await run_in_threadpool(parse, file, mode)
    id = job['id']
    deadline = time.monotonic() + timeout
    while job['state'] in ('queued', 'running'):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            url=f'/results/{id}'+{'markdown':'/markdown','json':'?output=json','text':'/text','zip':'/download'}[output]
            return JSONResponse({'result_url':url,'id': id, 'state': job['state'],
                                 'markdown_url': f'/results/{id}/markdown'},
                                status_code=202, headers={'Location': f'/jobs/{id}', 'X-Job-Id': id})
        await asyncio.sleep(min(.25, remaining))
        job = await run_in_threadpool(lookup, id)
    return await run_in_threadpool(deliver, id, output)
