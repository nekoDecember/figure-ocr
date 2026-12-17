"""Run inside Compose. Generated samples only, no calls to a real LLM."""
import json
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch
import httpx
import pymupdf as pdf
from PIL import Image
from sample import sample
import pipeline as p


def run():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        f=root/'sample.pdf'
        f.write_bytes(sample())
        r=p.extract(f,'standard',print)
        print(r['figures'],r['seconds'])
        assert len(r['figures'])==1
        x,y,right,b=r['figures'][0]['box']
        assert x<135 and right>1030 and 325<y<420 and 990<b<1130
        crop=(root/r['figures'][0]['path']).read_bytes()
        with pdf.open(f) as doc:
            p.render(doc[0]).save(root/'scan.png')
        scan=p.extract(root/'scan.png','standard',print)
        assert 'Quarterly' in scan['pages'][0]['text']
        assert scan['figures']
        print('scan',scan['seconds'])
        assert not p.extract(f,'fast',print)['figures']
        assert p.extract(f,'full',print)['figures'][0]['kind']=='page'
        def mock(url,headers,timeout,json):
            import base64
            msg=json['messages'][0]['content']
            assert base64.b64decode(msg[1]['image_url']['url'].split(',')[1])==crop
            assert 'comparison of sales' not in msg[0]['text']
            return httpx.Response(200,request=httpx.Request('POST',url),json={'choices':[{'message':{'content':'{"description":"test"}'}}]})
        with patch.object(p,'ROOT',root), patch.object(httpx,'post',side_effect=mock) as post:
            assert p.analyze(crop)[0]['description']=='test'
            assert not p.analyze(crop)[1] and post.call_count==2
        (root/'office.txt').write_text('Document example')
        for ext in ['doc','docx','xls','xlsx','ppt','pptx']:
            if ext.startswith('xls'):
                src=root/'test.csv'
                src.write_text('Sales,Count\nNorth,50')
            elif ext.startswith('ppt'):
                src=root/'test.odp'
                xml='<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:mimetype="application/vnd.oasis.opendocument.presentation" office:version="1.2"><office:body><office:presentation><draw:page draw:name="Page"><draw:frame><draw:text-box><text:p>Example slide</text:p></draw:text-box></draw:frame></draw:page></office:presentation></office:body></office:document-content>'
                import zipfile
                mime='application/vnd.oasis.opendocument.presentation'
                with zipfile.ZipFile(src,'w') as z:
                    z.writestr('mimetype',mime)
                    z.writestr('content.xml',xml)
                    z.writestr('META-INF/manifest.xml',f'<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"><manifest:file-entry manifest:full-path="/" manifest:media-type="{mime}"/><manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>')
            else:
                src=root/'office.txt'
            subprocess.run(['libreoffice','-env:UserInstallation=file:///tmp/verify-lo','--headless','--convert-to',ext,'--outdir',tmp,str(src)],check=True)
            path=src.with_suffix('.'+ext)
            assert path.exists()
            data=p.extract(path,'standard',print)
            print(ext,data['body'][:60],data['warnings'])
            assert data['body'] or data['pages']
        print('OK')


if __name__=='__main__':
    run()
