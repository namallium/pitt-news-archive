#!/usr/bin/env python3
"""Export the existing read-only news viewer as a static, reviewable website.
Run from news-migration-web using Python 3.9+ and the existing virtualenv.
Never publishes, makes network requests, or writes into the source archive.
"""
import argparse
import os
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlsplit, unquote, quote
from bs4 import BeautifulSoup
from PIL import Image
import server as viewer

HERE = Path(__file__).resolve().parent
CSP = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-src 'self'; base-uri 'none'; form-action 'none'; connect-src 'none'"
RASTER = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.avif'}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--archive', type=Path, default=HERE.parent / 'Pitt News Backup')
    ap.add_argument('--output', type=Path, default=HERE.parent / 'github-pages-export')
    args = ap.parse_args()
    archive, output = args.archive.expanduser().resolve(), args.output.expanduser().resolve()
    if output.exists() or output.is_relative_to(archive) or archive.is_relative_to(output):
        ap.error('Choose a new output folder outside the source archive. Existing folders are never overwritten.')
    if not output.parent.is_dir(): ap.error('Output parent folder does not exist.')
    data = {site: viewer.read_rows(archive, site) for site in viewer.SITES}
    if not all(data.values()): ap.error('Both site trackers must contain retained story folders.')
    # Serve raster images only. Raw HTML, SVG, documents and source metadata are never copied.
    original_assets = viewer.assets
    records = {}; omitted = []
    for site, rows in data.items():
        for num, story in rows.items():
            aa = original_assets(story)
            for a in aa:
                p = a.get('path')
                if p is None: continue
                try:
                    if p.suffix.lower() not in RASTER: raise ValueError('not an allowed raster format')
                    with Image.open(p) as im: im.verify()
                except Exception as exc:
                    omitted.append(f'{site}/{num}: {a["file"]} ({exc})')
                    a['path'] = None
            records[site,num] = aa
    viewer.assets = lambda s: records[s['site'],s['num']]
    routes = {'/': 'index.html', '/static/style.css': 'static/style.css', '/static/app.js': 'static/app.js'}
    for site, rows in data.items():
        routes[f'/{site}/'] = f'{site}/index.html'
        for num in rows:
            routes[f'/{site}/{num}/'] = f'{site}/{num}/index.html'
            routes[f'/preview/{site}/{num}/'] = f'{site}/{num}/preview.html'
            for a in records[site,num]:
                if a['path']:
                    routes[f'/asset/{site}/{num}/{a["id"]}'] = f'images/{site}/{num}/{a["upload"]}'
    def relative(target, current):
        return '/'.join(quote(x) for x in Path(os.path.relpath(target, Path(current).parent)).parts)
    def render(raw, current, preview=False):
        soup = BeautifulSoup(raw, 'html.parser')
        if soup.head is None: raise ValueError(f'Missing head: {current}')
        meta=soup.new_tag('meta', attrs={'http-equiv':'Content-Security-Policy','content':CSP})
        soup.head.insert(0,meta)
        soup.head.append(soup.new_tag('meta', attrs={'name':'referrer','content':'no-referrer'}))
        # No live iModules dependencies or toggles requiring server-side queries.
        for tag in soup.find_all(True):
            for attr in ('src','href'):
                val=tag.get(attr)
                if not isinstance(val,str): continue
                if attr=='href' and val.startswith('?old='):
                    tag.decompose(); break
                if val.startswith('/') and not val.startswith('//'):
                    target=routes.get(urlsplit(val).path)
                    if target is None: raise ValueError(f'Unresolved local route {val} in {current}')
                    tag[attr]=relative(target,current)
                elif attr=='src' and not val.startswith('data:'):
                    raise ValueError(f'Unexpected external resource {val} in {current}')
        footer=soup.select_one('.footer')
        if footer: footer.string='Unofficial archival migration workspace. Not the live University website.'
        if current=='index.html':
            note=soup.select_one('.muted.note')
            if note: note.string='Static export of the archived news. External stories include saved links rather than external article bodies. Migration marks are stored on this browser only.'
        return str(soup)
    with tempfile.TemporaryDirectory(prefix='.news-export-', dir=output.parent) as tmp:
        stage=Path(tmp)/'site'; stage.mkdir()
        def put(rel, content):
            p=stage/rel; p.parent.mkdir(parents=True,exist_ok=True);p.write_text(content,encoding='utf-8')
        for name in ('style.css','app.js'):
            dest=stage/'static'/name;dest.parent.mkdir(exist_ok=True);shutil.copyfile(HERE/'static'/name,dest)
        put('.nojekyll','')
        put('index.html',render(viewer.home(data),'index.html'))
        for site,rows in data.items():
            rel=f'{site}/index.html';put(rel,render(viewer.listing(site,rows),rel))
            for num,s in rows.items():
                aa=records[site,num]
                for a in aa:
                    if a['path']:
                        dest=stage/routes[f'/asset/{site}/{num}/{a["id"]}'];dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(a['path'],dest)
                rel=f'{site}/{num}/index.html';put(rel,render(viewer.story_page(s,rows,True),rel))
                v=viewer.body_versions(s,aa,True)
                rel=f'{site}/{num}/preview.html'
                raw='<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/static/style.css"></head><body class="preview-body">'+v['preview']+'</body></html>'
                put(rel,render(raw,rel,True))
            print(f'{viewer.SITES[site]}: {len(rows)} stories exported',flush=True)
        # Validate all generated resource paths, not text inside copyable HTML.
        for file in stage.rglob('*.html'):
            soup=BeautifulSoup(file.read_text(encoding='utf-8'),'html.parser')
            for tag in soup.find_all(True):
                for attr in ('src','href'):
                    val=tag.get(attr)
                    if not isinstance(val,str) or not val or val.startswith(('#','data:','mailto:','tel:')): continue
                    u=urlsplit(val)
                    if u.scheme or u.netloc: continue
                    dest=(file.parent/unquote(u.path)).resolve()
                    if not dest.is_relative_to(stage.resolve()) or not dest.is_file(): raise ValueError(f'Broken local reference: {file.relative_to(stage)} -> {val}')
        size=sum(p.stat().st_size for p in stage.rglob('*') if p.is_file())
        if size > 1_000_000_000: raise ValueError('Export exceeds the GitHub Pages 1 GB published-site limit.')
        if output.exists(): raise FileExistsError(output)
        stage.rename(output)
    print(f'Export ready: {output}\nSize: {size/1e6:.1f} MB')
    if omitted:
        print('Images omitted (review before publishing):'); print('\n'.join(omitted))
    print('Review all exported content and confirm institutional permission before publishing. Nothing was uploaded.')

if __name__=='__main__': main()
