#!/usr/bin/env python3
"""Read-only, local Pitt news migration viewer. Python 3.9+; BeautifulSoup4."""
import argparse, csv, html, json, mimetypes, re, sys
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit, urljoin, parse_qs
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from bs4 import BeautifulSoup

HERE = Path(__file__).resolve().parent
SITES = {'giving': 'Giving News', 'alumni': 'Alumni News'}
OLD = {'giveto.pitt.edu','www.giveto.pitt.edu','alumni.pitt.edu','www.alumni.pitt.edu'}
IMAGES = {'.png','.jpg','.jpeg','.gif','.webp','.avif','.svg'}
DRUPAL = '/sites/default/files/assets/News'

def e(x): return html.escape(str(x or ''), quote=True)
def text(path, fallback=''):
    try: return path.read_text(encoding='utf-8-sig').strip()
    except (OSError, UnicodeError): return fallback

def json_file(path, default):
    try: return json.loads(text(path))
    except (ValueError, TypeError): return default

def safe_child(base, name):
    """Resolve only real files within the specified directory; no symlink escape."""
    if not isinstance(name,str) or not name or '\\' in name: return None
    p = base / name
    try:
        if not p.resolve().is_relative_to(base.resolve()) or p.is_symlink(): return None
        return p if p.is_file() else None
    except (OSError, ValueError): return None

def safe_url(value):
    try: return urlsplit(value).scheme.lower() in ('https','http') and bool(urlsplit(value).hostname)
    except ValueError: return False

def read_rows(root, site, only=None):
    base=root/SITES[site]
    with (base/'migration-tracker.csv').open(encoding='utf-8-sig',newline='') as f:
        rows=list(csv.DictReader(f))
    result={}
    for row in rows:
        name=row.get('folder',''); m=re.match(r'^(\d+) - ',name)
        if not m or Path(name).name!=name: continue
        p=base/name
        if not p.is_dir() or p.is_symlink(): continue
        n=m.group(1)
        if only is not None and n != only: continue
        if n in result: raise ValueError(f'Duplicate story number {site}/{n}')
        result[n]={'site':site,'num':n,'folder':p,'row':row,
            'title':text(p/'headline.txt',row.get('headline','')),
            'article_title':text(p/'article-headline.txt'),
            'summary':text(p/'summary.txt',row.get('summary','')),
            'source':text(p/'source-url.txt',row.get('url','')),
            'external':text(p/'external-url.txt'),
            'kind':row.get('kind','internal'),'status':row.get('status','')}
    return dict(sorted(result.items(),key=lambda x:int(x[0])))

def assets(story):
    p=story['folder']; prefix=f"{story['site']}-{story['num']}-"
    entries=json_file(p/'assets.json',[])
    if not isinstance(entries,list): entries=[]
    records=[]; seen=set(); used=set()
    def add(a):
        if not isinstance(a,dict): return
        role=a.get('role'); file=a.get('file',''); path=safe_child(p,file)
        if role not in ('thumbnail','banner','inline') or file in seen: return
        if not isinstance(file,str) or Path(file).suffix.lower() not in IMAGES: return
        seen.add(file)
        ext=Path(file).suffix.lower(); original=Path(file).name
        if role=='banner': upload=prefix+'banner'+ext
        elif role=='thumbnail': upload=original
        else:
            upload=original if original.startswith(prefix) else prefix+original
        upload=re.sub(r'[^A-Za-z0-9_.-]','-',upload)
        candidate=upload; i=2
        while candidate.lower() in used:
            candidate=f'{Path(upload).stem}-{i}{ext}'; i+=1
        used.add(candidate.lower())
        records.append(dict(a,role=role,file=file,path=path,upload=candidate,id=str(len(records))))
    for a in entries: add(a)
    for f in sorted(p.iterdir()):
        if f.is_file() and f.suffix.lower() in IMAGES:
            role='thumbnail' if f.stem.lower()=='thumbnail' else 'banner' if f.stem.lower() in ('banner',prefix+'banner') else None
            if role: add({'role':role,'file':f.name})
    inline=p/'inline-images'
    if inline.is_dir() and not inline.is_symlink():
        for f in sorted(inline.iterdir()):
            if f.is_file() and f.suffix.lower() in IMAGES: add({'role':'inline','file':str(f.relative_to(p))})
    return records

def asset_url(story,a,download=False):
    return f"/asset/{story['site']}/{story['num']}/{a['id']}"+('?download=1' if download else '')

def match_asset(src, aa):
    try: decoded=unquote(urlsplit(src).path).lstrip('./'); basename=Path(decoded).name
    except (ValueError,TypeError): return None
    exact=[]; loose=[]
    for a in aa:
        keys=[a.get('file',''),a.get('drupal_filename',''),a.get('upload',''),a.get('original_filename',''),a.get('source_saved_path',''),a.get('url','')]
        keys=[unquote(urlsplit(str(k)).path).lstrip('./') for k in keys if k]
        if decoded in keys or src==a.get('url'): exact.append(a)
        elif any(Path(k).name==basename for k in keys): loose.append(a)
    pool=exact or loose
    return pool[0] if len(pool)==1 else None

def body_versions(story, aa, remove_old=True):
    raw=text(story['folder']/'story-body.html'); soup=BeautifulSoup(raw,'html.parser')
    warnings=[]; embeds=[]; old_count=0; banner_in_body=False
    # Only the cleaned article is used; never render the original logged-in page.
    for t in soup.find_all(['script','form','object','embed','base','link','meta']): t.decompose()
    for t in soup.find_all(True):
        for attr in list(t.attrs):
            if attr.lower().startswith('on') or attr in ('srcdoc','formaction','srcset','data-srcset'): del t[attr]
        if t.name=='a' and t.get('href'):
            h=t['href']; target=urljoin(story['source'],h)
            try: old=urlsplit(target).hostname in OLD
            except ValueError: old=False
            if old and not h.startswith('#'):
                old_count+=1
                if remove_old: t.unwrap(); continue
            if not h.startswith('#') and not (safe_url(target) or target.startswith(('mailto:','tel:'))): t.unwrap(); continue
            if not h.startswith('#'): t['href']=target
            t.attrs.pop('target',None)
        if t.name=='img':
            src=t.get('src',''); a=match_asset(src,aa)
            if a:
                t['src']=DRUPAL+'/'+quote(a['upload']) if a['role']!='thumbnail' else src
                if a['role']=='banner': banner_in_body=True
                if not a['path']: warnings.append('Missing image file: '+a['file'])
            else: warnings.append('Unmatched image reference: '+src)
        if t.name=='iframe':
            src=t.get('src','')
            if safe_url(src): embeds.append(src)
            else: warnings.append('Unsupported iframe URL'); t.decompose()
    full=str(soup)
    # Keep full HTML available. For the separate Drupal banner field, remove only
    # the matched banner image, leaving any captions and other text in place.
    no_banner=BeautifulSoup(full,'html.parser')
    for im in no_banner.find_all('img'):
        a=match_asset(im.get('src',''),aa)
        if a and a['role']=='banner': im.decompose()
    preview=BeautifulSoup(full,'html.parser')
    for im in preview.find_all('img'):
        a=match_asset(im.get('src',''),aa)
        if a and a['path']: im['src']=asset_url(story,a)
        else:
            new=preview.new_tag('span',attrs={'class':'missing-image'});new.string='[Image not available locally: '+(im.get('alt') or Path(urlsplit(im.get('src','')).path).name or 'unknown')+']';im.replace_with(new)
    for t in preview.find_all(['iframe','video','audio','source']):
        if t.name=='source': t.decompose();continue
        new=preview.new_tag('p',attrs={'class':'embed-note'});new.string='External media (not loaded offline): '+t.get('src','embedded media');t.replace_with(new)
    for a in preview.find_all('a'):
        if a.get('href','').startswith('#'): continue
        a.attrs.pop('href',None)
    return {'full':full,'body':str(no_banner),'preview':str(preview),'banner_in_body':banner_in_body,'warnings':list(dict.fromkeys(warnings)), 'embeds':list(dict.fromkeys(embeds)),'old_count':old_count}

def shell(title, content, active=''):
    nav = ''.join(f'<a href="/{k}/" class="{"active" if k==active else ""}">{e(v)}</a>' for k,v in SITES.items())
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)} | Pitt News Archive</title><link rel="stylesheet" href="/static/style.css"><script defer src="/static/app.js"></script></head><body><header class="mast"><div class="wrap mast-inner"><a class="brand" href="/"><span class="pitt">PITT</span><span>News Archive<small>Migration workspace</small></span></a><nav aria-label="News sections">{nav}</nav></div></header><main class="wrap">{content}</main><footer class="wrap footer">Local migration workspace · Read-only archive · Not a live University website</footer><div id="toast" role="status" aria-live="polite"></div></body></html>'''

def home(data):
    cards=''.join(f'<a class="section-card" href="/{s}/"><span class="eyebrow">NEWS COLLECTION</span><h2>{e(SITES[s])}</h2><p>{len(rows)} archived entries</p><span class="arrow">Browse stories →</span></a>' for s,rows in data.items())
    return shell('Home',f'<section class="intro"><span class="eyebrow">PHILANTHROPIC &amp; ALUMNI ENGAGEMENT</span><h1>Pitt News Archive</h1><p>Browse preserved stories, preview article content and copy fields for Drupal. Your original backup files remain unchanged.</p></section><div class="section-grid">{cards}</div><p class="muted note">This workspace reads your local archive directly. External stories include their saved links, not the external article body.</p>')

def listing(site, rows):
    cards=[]
    for n, s in rows.items():
        aa=assets(s); thumb=next((a for a in aa if a['role']=='thumbnail' and a['path']),None)
        img=f'<img loading="lazy" src="{asset_url(s,thumb)}" alt="{e(thumb.get("alt",""))}">' if thumb else '<div class="placeholder">No saved thumbnail</div>'
        external=s['kind'].startswith('external'); kind='External link' if external else 'Article'
        url=f'/{site}/{n}/'; search=e(' '.join([n,s['title'],s['summary'],s['article_title']]).lower())
        cards.append(f'<article class="news-card" data-search="{search}" data-kind="{"external" if external else "internal"}"><a class="thumb" href="{url}" tabindex="-1" aria-hidden="true">{img}</a><div class="card-content"><div class="meta">#{n} · {kind}<span class="migration-mark" data-story="{site}-{n}"></span></div><h2><a href="{url}">{e(s["title"])}</a></h2><p>{e(s["summary"])}</p><a class="text-link" href="{url}">Open story →</a></div></article>')
    return shell(SITES[site],f'<div class="crumb"><a href="/">Archive</a> / {e(SITES[site])}</div><section class="intro"><span class="eyebrow">NEWS COLLECTION</span><h1>{e(SITES[site])}</h1><p>{len(rows)} retained entries. Select a story to preview the archive and copy content for Drupal.</p></section><div class="toolbar"><label>Search stories<input id="search" type="search" placeholder="Headline, summary or story number"></label><label>Content type<select id="kind"><option value="all">All stories</option><option value="internal">Internal articles</option><option value="external">External links</option></select></label><label>Migration status<select id="progress"><option value="all">All</option><option value="todo">Not marked</option><option value="done">Migrated</option></select></label></div><p id="count" class="muted" aria-live="polite">{len(rows)} stories</p><div class="news-grid" id="news-grid">{"".join(cards)}</div><p id="empty" hidden>No matching stories.</p>',site)

def field(label,value,ident,code=False):
    return f'<div class="field"><div class="field-head"><label for="{ident}">{e(label)}</label><button type="button" data-copy="{ident}">Copy {"HTML" if code else "text"}</button></div><textarea id="{ident}" readonly rows="{8 if code else 2}" class="{"code" if code else ""}">{e(value)}</textarea></div>'

def story_page(s, rows, remove_old=True):
    site=s['site']; n=s['num']; aa=assets(s); version=body_versions(s,aa,remove_old)
    external=s['kind'].startswith('external'); numbers=list(rows); idx=numbers.index(n)
    prev=f'<a href="/{site}/{numbers[idx-1]}/">← Previous story</a>' if idx else '<span></span>'
    nxt=f'<a href="/{site}/{numbers[idx+1]}/">Next story →</a>' if idx+1<len(numbers) else ''
    banner=next((a for a in aa if a['role']=='banner' and a['path']),None)
    hero=f'<img class="hero" src="{asset_url(s,banner)}" alt="{e(banner.get("alt",""))}">' if banner and not version['banner_in_body'] else ''
    if external:
        dest=s['external'] or s['source']
        dest_link=f'<a target="_blank" rel="noopener" href="{e(dest)}">Open saved destination ↗</a>' if safe_url(dest) else 'No usable destination.'
        article=f'<div class="notice">External story. Only listing metadata and thumbnail were archived. {dest_link}</div>'
    elif version['full'].strip():
        article=f'{hero}<iframe class="article-preview" id="article-frame" title="Archived article preview" sandbox="allow-same-origin" src="/preview/{site}/{n}/?old={int(remove_old)}"></iframe>'
    else: article='<div class="notice">No extracted article HTML is available.</div>'
    items=[]
    for a in aa:
        if a['path']:
            items.append(f'<div class="asset"><img loading="lazy" src="{asset_url(s,a)}" alt="{e(a.get("alt",""))}"><div><strong>{e(a["role"].title())}</strong><span class="filename">{e(a["upload"])}</span><a class="text-link" href="{asset_url(s,a,True)}" download="{e(a["upload"])}">Download image ↓</a></div></div>')
        else: items.append(f'<div class="asset missing"><div><strong>{e(a["role"].title())} missing</strong><span class="filename">{e(a["file"])}</span></div></div>')
    if not any(a['role']=='thumbnail' and a['path'] for a in aa): items.append('<p class="muted">No saved thumbnail found.</p>')
    warnings=''.join(f'<li>{e(w)}</li>' for w in version['warnings'])
    fields=field('Article title',s['article_title'] or s['title'],'title')+field('Summary / subtitle',s['summary'],'summary')
    if s['article_title'] and s['article_title']!=s['title']: fields+=field('Original listing headline',s['title'],'listing-title')
    fields+=field('Original source URL',s['source'],'source')
    if external: fields+=field('External destination URL',s['external'] or s['source'],'external')
    else:
        if banner: fields+=field('Drupal banner filename',banner['upload'],'banner-name')
        fields+=f'<div class="notice small">Image paths use <code>{e(DRUPAL)}/</code>. Upload the images using the download filenames below. {version["old_count"]} old-site text link(s) {"removed from the copy" if remove_old else "retained"}.</div><p><a href="?old={int(not remove_old)}">{"Keep old-site hyperlinks" if remove_old else "Remove old-site hyperlinks"}</a></p>'
        fields+=field('Story HTML (for a separate banner field)',version['body'],'body-html',True)
        if version['banner_in_body']: fields+=f'<details><summary>HTML including banner</summary>{field("Full article HTML",version["full"],"full-html",True)}</details>'
    embedlist=''.join(f'<li><a href="{e(u)}" target="_blank" rel="noopener noreferrer">{e(u)}</a></li>' for u in version['embeds'])
    embed_count=len(version['embeds'])
    embed_details=f'<details><summary>External media references ({embed_count})</summary><ul>{embedlist}</ul></details>' if embedlist else ''
    warning_details=f'<details open><summary>Review image references</summary><ul>{warnings}</ul></details>' if warnings else ''
    return shell(s['title'],f'<div class="crumb"><a href="/">Archive</a> / <a href="/{site}/">{e(SITES[site])}</a> / #{n}</div><div class="story-nav">{prev}{nxt}</div><div class="article-heading"><div class="meta">{e(SITES[site])} · Story {n} · {"External link" if external else "Internal article"}</div><h1>{e(s["article_title"] or s["title"])}</h1><p class="subtitle">{e(s["summary"])}</p><label class="mark-control"><input type="checkbox" data-migrate="{site}-{n}"> Mark as migrated on this browser</label></div><div class="story-layout"><section class="reading"><h2 class="section-title">Article preview</h2>{article}{embed_details}</section><aside class="migration"><h2>Copy to Drupal</h2>{fields}<h2>Story images</h2><p class="muted small">Download individual files with their upload-ready names. The archive files are not renamed.</p>{"".join(items)}{warning_details}</aside></div><div class="story-nav bottom-nav">{prev}{nxt}</div>',site)

class Handler(BaseHTTPRequestHandler):
    root=None
    def reply(self, body, status=200, ctype='text/html; charset=utf-8', extra=None):
        data=body.encode('utf-8') if isinstance(body,str) else body
        self.send_response(status);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; script-src 'self'; frame-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'; connect-src 'self'")
        for k,v in (extra or {}).items(): self.send_header(k,v)
        self.end_headers(); self.wfile.write(data)
    def do_GET(self):
        u=urlsplit(self.path); parts=[unquote(x) for x in u.path.split('/') if x]; query=parse_qs(u.query)
        if self.headers.get('Host','').split(':')[0] not in ('localhost','127.0.0.1'):
            return self.reply('Local access only.',403,'text/plain')
        try:
            if parts and parts[0]=='static' and len(parts)==2 and parts[1] in ('style.css','app.js'):
                p=HERE/'static'/parts[1];return self.reply(p.read_bytes(),ctype='text/css' if p.suffix=='.css' else 'text/javascript')
            if not parts: return self.reply(home({s:read_rows(self.root,s) for s in SITES}))
            if parts[0] in SITES:
                rows=read_rows(self.root,parts[0]);
                if len(parts)==1: return self.reply(listing(parts[0],rows))
                if len(parts)==2 and parts[1] in rows: return self.reply(story_page(rows[parts[1]],rows,query.get('old',['1'])[0]!='0'))
            if len(parts) in (3,4) and parts[0] in ('preview','asset') and parts[1] in SITES:
                rows=read_rows(self.root,parts[1],parts[2]); story=rows.get(parts[2]);
                if story:
                    aa=assets(story)
                    if parts[0]=='preview' and len(parts)==3:
                        v=body_versions(story,aa,query.get('old',['1'])[0]!='0')
                        return self.reply('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/static/style.css"></head><body class="preview-body">'+v['preview']+'</body></html>')
                    if parts[0]=='asset' and len(parts)==4:
                        a=next((x for x in aa if x['id']==parts[3] and x['path']),None)
                        if a:
                            ct=mimetypes.guess_type(a['path'].name)[0] or 'application/octet-stream'
                            extra={'Content-Disposition':f'attachment; filename="{a["upload"]}"'} if query.get('download') or ct=='image/svg+xml' else {}
                            return self.reply(a['path'].read_bytes(),ctype=ct,extra=extra)
            return self.reply(shell('Not found','<h1>Not found</h1><p><a href="/">Return to archive</a></p>'),404)
        except (OSError,ValueError,KeyError,TypeError) as ex:
            print('Read error:',ex,file=sys.stderr);return self.reply(shell('Archive read error','<h1>Archive read error</h1><p>Check the archive location and migration tracker files in Terminal.</p>'),500)

def main():
    global DRUPAL
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--archive',type=Path,default=HERE.parent/'Pitt News Backup');ap.add_argument('--port',type=int,default=8765);ap.add_argument('--drupal-path',default=DRUPAL);args=ap.parse_args()
    if not re.fullmatch(r'/sites/default/files/[A-Za-z0-9_/-]+',args.drupal_path): ap.error('Use a Drupal public files path.')
    DRUPAL=args.drupal_path.rstrip('/');Handler.root=args.archive.expanduser().resolve()
    try:
        for site in SITES:
            print(f'{SITES[site]}: {len(read_rows(Handler.root,site))} stories')
    except (OSError,ValueError) as exc: ap.error(str(exc))
    print(f'Archive: {Handler.root}\nOpen http://localhost:{args.port}/ in Chrome. Ctrl+C to stop.',flush=True)
    with ThreadingHTTPServer(('127.0.0.1',args.port),Handler) as server:
        try: server.serve_forever()
        except KeyboardInterrupt: print('\nStopped.')
if __name__=='__main__': main()
