import base64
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
        for path in [folder/'content.json',folder/'content.md',*(folder/'figures').glob('*.png')]:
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


app=FastAPI(lifespan=lifespan)


@app.middleware('http')
async def no_store(request, call_next):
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
def result(id:str, preview:bool=False):
    job=lookup(id)
    path=p.ROOT/id/'content.json'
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
    """完了したジョブのMarkdownを取得します。"""
    job = lookup(id)
    headers = {'X-Job-Id': id}
    if job['state'] == 'failed':
        discard(id)
        raise HTTPException(422, job['message'], headers=headers)
    if job['state'] != 'done':
        raise HTTPException(409, job['message'], headers=headers)
    folder = p.ROOT / id
    body = (folder / 'content.md').read_text(encoding='utf-8')
    report = json.loads((folder / 'content.json').read_text(encoding='utf-8'))
    headers['X-Warning-Count'] = str(len(report['warnings']))
    for figure in report['figures']:
        path = figure['path']
        encoded = base64.b64encode((folder / path).read_bytes()).decode('ascii')
        body = body.replace(f']({path})', f'](data:image/png;base64,{encoded})')
    discard(id)
    return MarkdownResponse(body, headers=headers)


@app.post('/v1/ocr', response_class=MarkdownResponse,
          responses={202: {'description': '処理中。Locationから進捗を取得できます。'}})
async def ocr(file: UploadFile, mode: Literal['fast', 'standard', 'full'] = Form('standard'),
              output: Literal['markdown'] = Form('markdown'),
              timeout: int = Form(300, ge=1, le=3600)):
    """解析の完了を待ち、Markdownを返します。"""
    job = await run_in_threadpool(parse, file, mode)
    id = job['id']
    deadline = time.monotonic() + timeout
    while job['state'] in ('queued', 'running'):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return JSONResponse({'id': id, 'state': job['state'],
                                 'markdown_url': f'/results/{id}/markdown'},
                                status_code=202, headers={'Location': f'/jobs/{id}', 'X-Job-Id': id})
        await asyncio.sleep(min(.25, remaining))
        job = await run_in_threadpool(lookup, id)
    return await run_in_threadpool(markdown, id)
