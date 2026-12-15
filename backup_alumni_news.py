#!/usr/bin/env python3
"""Pitt migration backup, standardized edition. Python 3.9+.
Four standalone scripts share the same engine. Authorized public content only.
No GitHub publishing, cleanup, deletion, or modification of the protected news archive.
"""
import argparse, csv, hashlib, json, mimetypes, re, time, shutil, sys, tempfile
from pathlib import Path
from datetime import datetime
from urllib.parse import urljoin, urlsplit, parse_qs, quote, unquote
from html import escape
from bs4 import BeautifulSoup, Comment
from PIL import Image, ImageOps

MODE = 'alumni'

SITES = {'giving': ('Giving News','https://www.giveto.pitt.edu/s/1729/18/interior-giving.aspx?sid=1729&gid=2&pgid=2190'), 'alumni': ('Alumni News','https://www.alumni.pitt.edu/s/1729/alumni/interior.aspx?sid=1729&gid=2&pgid=3183')}
HOSTS = {'www.giveto.pitt.edu','giveto.pitt.edu','www.alumni.pitt.edu','alumni.pitt.edu'}
class Blocked(Exception): pass

def txt(tag): return tag.get_text(' ',strip=True) if tag else ''
def absolute(base, value): return urljoin(base,value) if value else ''
def key(url, title):
    u=urlsplit(url); q=parse_qs(u.query)
    if u.hostname in HOSTS and q.get('pgid'): return 'pitt-'+q['pgid'][0]
    return url.split('#')[0] or title


# Publication timestamps on listing cards. Preserve the displayed value and do
# not invent a timezone or a time of day. Only absent seconds default to 00.
DATE_FIELDS = ['published_date','published_time','published_raw','published_source','published_seconds_assumed']
DATE_SELECTORS = ('[itemprop="datePublished"]', 'time', '.published-date', '.publishedDate', '.publishDate', '.newsDate', '.news-date', '.publication-date', '.date')
DATE_PATTERN = r'(?:\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2}|[A-Za-z]+\.?\s+\d{1,2},?\s+\d{4})'
TIME_PATTERN = r'\d{1,2}:\d{2}(?::\d{2})?\s*(?:[AP]M)?'

def publication_parts(raw):
    original=raw.strip()
    value=re.sub(r'\s+', ' ', original).strip()
    value=re.sub(r'^(?:Published(?:\s+(?:on|date))?|Publication date|Date published)\s*:?\s*', '', value, flags=re.I)
    m=re.fullmatch(r'('+DATE_PATTERN+r')(?:\s*(?:at\s+|[T,|–—-]\s*)?('+TIME_PATTERN+r'))?', value, re.I)
    if not m: return None
    d,t=m.groups(); date=None
    for fmt in ('%m/%d/%Y','%Y-%m-%d','%B %d, %Y','%B %d %Y','%b %d, %Y','%b %d %Y'):
        try: date=datetime.strptime(d.replace('.',''),fmt); break
        except ValueError: pass
    if date is None: return None
    formatted_time=''; assumed=''
    if t:
        t=re.sub(r'\s*([AP]M)$',r' \1',t.strip(),flags=re.I).upper()
        for fmt in ('%I:%M:%S %p','%I:%M %p','%H:%M:%S','%H:%M'):
            try:
                parsed=datetime.strptime(t,fmt)
                formatted_time=parsed.strftime('%I:%M:%S %p')
                assumed='yes' if t.count(':')==1 else 'no'
                break
            except ValueError: pass
        if not formatted_time: return None
    return dict(published_date=date.strftime('%m/%d/%Y'),published_time=formatted_time,published_raw=original,published_source='',published_seconds_assumed=assumed)

def card_publication(card,title,selector=None):
    def values(nodes):
        found=[]
        for node in nodes:
            visible=txt(node)
            # Prefer a full displayed value over an attribute that may be UTC.
            parsed=publication_parts(visible) if visible else None
            if not parsed and not visible:
                raw=node.get('datetime') or node.get('content') or node.get('value') or ''
                parsed=publication_parts(raw) if raw else None
            if parsed: found.append(parsed)
        return found
    if selector:
        matches=values(card.select(selector))
    else:
        matches=values(card.select(', '.join(DATE_SELECTORS)))
        # The new field is immediately after the title. Only accept a whole
        # date/time value, not a date mentioned inside article summary text.
        if title:
            sibling=title.find_next_sibling()
            if sibling: matches.extend(values([sibling]))
    if not matches: return {}
    dates={m['published_date'] for m in matches}
    times={m['published_time'] for m in matches if m['published_time']}
    if len(dates)!=1 or len(times)>1: return {}
    result=next((m for m in matches if m['published_time']),matches[0])
    result['published_source']='listing'
    return result

def write_publication(folder, data):
    # Add a sidecar rather than changing existing protected article assets.
    if not data.get('published_date'): return
    payload={k:data.get(k,'') for k in DATE_FIELDS}
    dump(folder/'publication.json',payload)
    save_text(folder/'published-date.txt',payload['published_date']+'\n')
    if payload['published_time']:
        save_text(folder/'published-time.txt',payload['published_time']+'\n')


def inventory(html, base, date_selector=None):
    soup=BeautifulSoup(html,'lxml'); rows=[]; seen=set()
    for card in soup.select('.news-tc-item, .newsItem'):
        featured='news-tc-item' in card.get('class',[])
        title=card.select_one('h3' if featured else '.title')
        link=card.select_one('.button-wrap a[href]' if featured else '.title a[href]')
        summary=card.select_one('.news-text .text' if featured else '.preview')
        img=card.select_one('img'); headline=txt(title)
        if not headline: continue
        raw_href=link.get('href','').strip() if link else ''
        href=absolute(base,raw_href) if raw_href and not raw_href.startswith('#') else ''
        if urlsplit(href).scheme not in ('http','https'): href=''
        k=key(href,headline)
        if k in seen: continue
        seen.add(k)
        rows.append(dict(headline=headline,summary=txt(summary),url=href,thumbnail_url=absolute(base,img.get('src')) if img else '',thumbnail_alt=img.get('alt','') if img else '',kind='internal' if urlsplit(href).hostname in HOSTS else 'external' if href else 'missing link',featured=featured,key=k,**card_publication(card,title,date_selector)))
    return rows

def article(html, base):
    soup=BeautifulSoup(html,'lxml'); body=soup.select_one('.newsBody')
    if not body or not txt(body): raise ValueError('Article body missing or empty')
    title=txt(soup.select_one('#ContentPageName h1'))
    date=txt(soup.select_one('.newsDate'))
    byline=''
    for p in body.select('p')[:8]:
        if re.match(r'^[-–—\s]*By\s+',txt(p),re.I): byline=txt(p);break
    images=[]; banner_found=False
    for im in body.select('img'):
        src=absolute(base,im.get('src') or im.get('data-src'))
        if not src: continue
        parent=im.parent; style=parent.get('style','').lower().replace(' ','')
        # A named hero or a prominent full-width first image is a candidate banner.
        name=urlsplit(src).path.lower()
        is_banner=not banner_found and not images and 'float:' not in style and ('hero' in name or 'banner' in name or re.search(r'945x\d+',name) or 'width:100%' in style or 'text-align:center' in style)
        banner_found |= bool(is_banner)
        images.append((im,src,'banner' if is_banner else 'inline'))
    return title,date,byline,body,images

def slug(s): return re.sub(r'[^\w.-]+','-',s,flags=re.UNICODE).strip('-.')[:105] or 'story'
def save_text(path,value): path.write_text(value,encoding='utf-8')
def check(response):
    if not response: raise RuntimeError('No HTTP response')
    if response.status in (401,403,429) or response.headers.get('cf-mitigated')=='challenge': raise Blocked(f'Access restricted: HTTP {response.status}. Stop and contact site administrator.')
    if response.status>=400: raise RuntimeError(f'HTTP {response.status}')

def download(context,url,folder,stem):
    if not url or urlsplit(url).scheme not in ('http','https'): raise ValueError('Missing or unsupported image URL')
    r=context.request.get(url,timeout=30000,max_redirects=5);check(r)
    ct=r.headers.get('content-type','').split(';')[0].lower()
    if not ct.startswith('image/'): raise ValueError('Not an image: '+ct)
    ext={'image/jpeg':'.jpg','image/png':'.png','image/webp':'.webp','image/gif':'.gif','image/svg+xml':'.svg'}.get(ct,mimetypes.guess_extension(ct) or '.img')
    data=r.body()
    if not data: raise ValueError('Empty image')
    folder.mkdir(parents=True,exist_ok=True); path=folder/(stem+ext);path.write_bytes(data);return path

def clean(body,base):
    for t in body.select('script,style,form,object,embed,template,noscript,input,button,link,meta,base'): t.decompose()
    for t in body.find_all(True):
        for a in list(t.attrs):
            if a.startswith('on') or a in ('style','class','width','height','srcset','sizes','data-src','data-srcset','data-original','srcdoc'): 
                if a=='class' and 'caption' in t.get('class',[]): t[a]=['caption']
                elif a=='class' and 'readmore' in t.get('class',[]): t[a]=['readmore']
                else: del t.attrs[a]
        if t.name in ('a','iframe','img'):
            a='href' if t.name=='a' else 'src'
            if t.get(a) and not t[a].startswith('#'):
                u=absolute(base,t[a]);
                if urlsplit(u).scheme in ('http','https','mailto','tel') or u.startswith('/sites/'): t[a]=u if not t[a].startswith('/sites/') else t[a]
                else: del t.attrs[a]
        if t.name=='img': t['style']='max-width:100%;height:auto;';t['loading']='lazy'
        if t.name=='iframe': t['style']='width:100%;aspect-ratio:16/9;height:auto;border:0;';t['loading']='lazy'
    return body.decode_contents()

BASE = 'https://www.giveto.pitt.edu/s/1729/2-pittsburgh/interior.aspx?sid=1729&gid=2&pgid='
DEFAULTS = [
    dict(group='Chancellor Circle Newsletter',kind="newsletter",edition='May 2026',url=BASE+'7730'),
    dict(group='Chancellor Circle Newsletter',kind="newsletter",edition='September 2025',url=BASE+'7470'),
    dict(group='Chancellor Circle Newsletter',kind="newsletter",edition='June 2025',url=BASE+'7403'),
    dict(group='Legacy Newsletter',kind="newsletter",edition='June 2026',url=BASE+'7745'),
    dict(group='Legacy Newsletter',kind="newsletter",edition='June 2025',url=BASE+'7431'),
    dict(group='Legacy Newsletter',kind="newsletter",edition='February 2025',url=BASE+'7304'),
]

# Newsletter-specific listing discovery. The previous news card parser and
# article extraction functions above are retained from backup_news.py.
GENERIC = re.compile(r'^(read\s*more|learn\s*more|more|click\s*here|watch(?:\s*now|\s*video)?|view(?:\s*more)?|full story|continue reading|read the (?:full )?story)[\s.!»→]*$', re.I)
GROUPS = {'Chancellor Circle Newsletter':'cc','Legacy Newsletter':'legacy'}

def dump(path, obj):
    save_text(path,json.dumps(obj,ensure_ascii=False,indent=2))

def csv_save(path, rows, fields):
    temp=path.with_suffix('.tmp')
    with temp.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows(rows)
    temp.replace(path)

def src_of(im,base):
    return absolute(base,im.get('data-src') or im.get('data-original') or im.get('src')) if im else ''

def link_of(a,base):
    raw=a.get('href','').strip()
    if not raw or raw.startswith('#'): return ''
    u=absolute(base,raw);return u.split('#')[0] if urlsplit(u).scheme in ('http','https') else ''

def content_root(doc, selector=None, require_links=True):
    if selector:
        t=doc.select_one(selector)
        if not t or not txt(t): raise ValueError('No content at '+selector)
        return t,selector
    for sel in ('#ContentMiddle','#ContentMiddleLayoutBanner','#main','main','#ContentMain','#ContentBody','[role=main]'):
        t=doc.select_one(sel)
        if t and txt(t) and (not require_links or t.select('a[href]')): return t,sel
    raise ValueError('No recognized content container; inspect original-listing.html and use --selector')

def discover_chancellor(html,base,selector=None):
    doc=BeautifulSoup(html,'lxml'); root,sel=content_root(doc,selector)
    for t in root.select('script,style,form,nav,header,footer,template,noscript,.adminOnly,.imodAdmin'):
        t.decompose()
    anchors=[a for a in root.select('a[href]') if link_of(a,base)]
    all_rows={}; excluded=[]
    def section(a,block):
        for h in a.find_all_previous(['h1','h2','h3','h4','h5','h6']):
            if root not in h.parents or h is block or block in h.parents or h in block.parents: continue
            if h.find('a') or h.find_parent('a'): continue
            if txt(h): return txt(h)
        return ''
    for a in anchors:
        u=link_of(a,base); k=key(u,'')
        if k==key(base,''): continue
        if Path(urlsplit(u).path).suffix.lower() in ('.jpg','.jpeg','.png','.gif','.webp','.svg','.pdf','.docx','.zip'):
            excluded.append({'url':u,'link_text':txt(a),'reason':'asset or document link'});continue
        label=txt(a); heading=a.find(['h2','h3','h4','h5','h6']) or a.find_parent(['h2','h3','h4','h5','h6'])
        block=a; best=a
        for parent in a.parents:
            if parent is root: break
            if parent.name not in ('div','td','tr','table','article','section','li','p'): continue
            keys={key(link_of(x,base),'') for x in parent.select('a[href]') if link_of(x,base)}
            if len(keys)>1: break
            if len(txt(parent))>2500 or len(parent.select('img'))>3: break
            best=parent
        block=best
        hs=[h for h in block.find_all(['h2','h3','h4','h5','h6']) if txt(h) and not GENERIC.match(txt(h))]
        title=txt(heading) or (txt(hs[0]) if hs else '')
        if not title and label and not GENERIC.match(label): title=label
        if not title:
            for t in block.select('strong,b'):
                if len(txt(t))>5 and not GENERIC.match(txt(t)):
                    title=txt(t);break
        im=a.find('img') or block.find('img')
        paragraphs=[]
        for p in block.find_all('p'):
            s=txt(p)
            if s and s!=title and s!=label and not GENERIC.match(s): paragraphs.append(s)
        summary='\n'.join(dict.fromkeys(paragraphs))
        if not summary and block is not a:
            summary=txt(block)
            for v in (title,label):
                if v and summary.startswith(v): summary=summary[len(v):].strip()
            if label and summary.endswith(label): summary=summary[:-len(label)].strip()
        strong=bool(title and (im or heading or hs or (GENERIC.match(label) and summary)))
        row=dict(key=k,headline=title or label or (im.get('alt','') if im else '') or u,summary=summary,url=u,thumbnail_url=src_of(im,base),thumbnail_alt=im.get('alt','') if im else '',kind='internal' if urlsplit(u).hostname in HOSTS else 'external',section=section(a,block),confidence='candidate' if strong else 'review',include='yes' if strong else 'no')
        score=(strong,bool(row['thumbnail_url']),bool(title),len(summary))
        if k not in all_rows or score>all_rows[k][0]: all_rows[k]=(score,row)
    rows=[v[1] for v in all_rows.values()]
    # Exclude story titles from section headings, including unlinked headings.
    titles={r['headline'] for r in rows if r['include']=='yes'}
    for r in rows:
        if r['section'] in titles:
            first=next((a for a in anchors if key(link_of(a,base),'')==r['key']),None)
            if first is not None:
                r['section']=next((txt(h) for h in first.find_all_previous(['h1','h2','h3','h4','h5','h6']) if root in h.parents and txt(h) and txt(h) not in titles and not h.find('a') and not h.find_parent('a')),'')
    # Use the original precise news selectors where present; retain other candidates.
    for r in inventory(str(root),base):
        if r['key'] in all_rows:
            target=all_rows[r['key']][1];target.update({k:v for k,v in r.items() if k!='featured'});target['include']='yes';target['confidence']='original news card'
    return rows,excluded,sel

FIELDS_INV=['key','headline','summary','url','thumbnail_url','thumbnail_alt','kind','section','confidence','include']+DATE_FIELDS
FIELDS_TRACK=['key','headline','summary','url','kind','folder','status','date','byline','issues','section']+DATE_FIELDS

def discover_legacy(html, base, selector=None):
    doc = BeautifulSoup(html, 'lxml')
    root = doc.select_one(selector or '#ContentMiddleLayoutBanner')
    if root and root.select('.pgfeaturebox, .pgnewsbox, .pgnewsbox2'):
        rows=[]; seen=set(); section='Welcome'; excluded=[]
        for card in root.select('.pg-sectiontitle, .pgfeaturebox, .pgnewsbox, .pgnewsbox2'):
            if 'pg-sectiontitle' in card.get('class', []):
                section=txt(card); continue
            h=card.select_one('.pgnews-boxtitle2, .pgnews-boxtitle, h3, h2')
            headline=h.get_text(strip=False).strip() if h else ''
            a=next((a for a in card.select('a[href]') if re.search(r'read\s*more',txt(a),re.I)),None)
            if a is None: a=card.select_one('a[href]')
            u=link_of(a,base) if a else ''
            if not headline or not u:
                excluded.append(dict(reason='Incomplete Legacy card',headline=headline,url=u)); continue
            k=key(u,headline)
            if k in seen: continue
            seen.add(k)
            im=card.select_one('img'); image=src_of(im,base)
            if not image:
                for el in [card]+card.select('[style]'):
                    m=re.search(r'url\(\s*[\"\']?([^\)\"\']+)',el.get('style',''))
                    if m:
                        image=absolute(base,m.group(1).strip()); break
            summary='\n'.join(txt(p) for p in card.select('.pgnews-boxp2, .pgnews-boxp') if txt(p))
            if not summary:
                summary='\n'.join(txt(p) for p in card.select('p') if txt(p) and not re.search(r'^read\s*more',txt(p),re.I))
            rows.append(dict(key=k,headline=headline,summary=summary,url=u,thumbnail_url=image,thumbnail_alt=im.get('alt','') if im else headline,kind='internal' if urlsplit(u).hostname in HOSTS else 'external',section=section,confidence='Legacy story card',include='yes'))
        if rows: return rows,excluded,selector or '#ContentMiddleLayoutBanner'
    # Older editions may use a different explicit content root. Review candidates.
    for candidate in ([selector] if selector else ['#ContentMiddleLayoutBanner', '#ContentMiddle', '#ContentMain']):
        node=doc.select_one(candidate)
        if node and node.select('a[href]'):
            rows,excluded,used=discover_chancellor(html,base,candidate)
            if any(r['include']=='yes' for r in rows):
                for r in rows:
                    r['confidence']='Legacy fallback: review'
                return rows,excluded,used
    raise ValueError('Legacy layout not recognized; inspect original-listing.html and supply --selector')


HERE=Path(__file__).resolve().parent
NEWS=MODE in SITES
GROUP= SITES[MODE][0] if NEWS else next(g for g,v in GROUPS.items() if v==MODE)
DRUPAL='/sites/default/files/assets/News/' if NEWS else '/sites/default/files/assets/Newsletter/'
DEFAULT_OUTPUT=HERE/('Pitt News Backup' if NEWS else 'Pitt Newsletter Backup - Standardized')
DEFAULT_SOURCE=HERE/('Pitt News Backup' if NEWS else 'Pitt Newsletter Backup')


def read_json(path, default=None):
    if not path.is_file(): return default
    return json.loads(path.read_text(encoding='utf-8-sig'))


def read_csv(path):
    if not path.is_file(): return []
    with path.open(encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))


def write_once(path, text):
    if not path.exists(): save_text(path,text)


def child(root, name):
    p=root/name
    if not p.resolve().is_relative_to(root.resolve()) or p.is_symlink():
        raise ValueError('Unsafe archive path: '+str(p))
    return p


def valid_image(path):
    try:
        if path.suffix.lower()=='.svg': return path.is_file() and path.stat().st_size>0
        with Image.open(path) as im: im.verify()
        return True
    except (OSError,ValueError): return False


def image_size(path):
    with Image.open(path) as im: return im.size


def navigate(page,url):
    response=page.goto(url,wait_until='domcontentloaded',timeout=60000);check(response)
    if re.search(r'just a moment|access denied|verify you are human',page.title(),re.I):
        raise Blocked('Access restricted; stop and contact site administrator.')
    page.wait_for_timeout(800)
    return page.content()


def fetch_asset(ctx,url,folder,stem,cache):
    source=cache.get(url)
    if source and valid_image(source):
        folder.mkdir(parents=True,exist_ok=True)
        out=folder/(stem+source.suffix.lower());shutil.copyfile(source,out);return out
    out=download(ctx,url,folder,stem)
    if not valid_image(out): raise ValueError('Invalid image: '+url)
    cache[url]=out
    return out


def asset(role,p,folder,url,alt='',**extra):
    return dict(role=role,file=p.relative_to(folder).as_posix(),drupal_filename=p.name,url=url,alt=alt,**extra)


def thumbnail(ctx,r,folder,prefix,cache):
    url=r['thumbnail_url']
    if NEWS:
        p=fetch_asset(ctx,url,folder,'thumbnail',cache)
        return asset('thumbnail',p,folder,url,r['thumbnail_alt'])
    original=fetch_asset(ctx,url,folder/'original-images',prefix+'-original-thumbnail',cache)
    out=folder/(prefix+'-thumbnail.png')
    with Image.open(original) as im:
        ImageOps.fit(ImageOps.exif_transpose(im).convert('RGBA'),(600,600),method=getattr(Image,'Resampling',Image).LANCZOS).save(out)
    return asset('thumbnail',out,folder,url,r['thumbnail_alt'],width=600,height=600,original_file=original.relative_to(folder).as_posix())


def preview(body,assets,folder):
    local=body
    for a in assets:
        local=local.replace(DRUPAL+quote(a['drupal_filename']),quote(a['file'],safe='/'))
    return '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><body>'+local+'</body></html>'


def source_editions(source,pid):
    root=source/GROUP
    if not root.is_dir(): return []
    return sorted(p for p in root.iterdir() if p.is_dir() and not p.is_symlink() and re.search(r'(?<!\d)'+re.escape(pid)+r'(?!\d)',p.name))


def old_story_index(olds):
    index={}; cache={}
    for old in olds:
        for r in read_csv(old/'images-review.csv'):
            p=child(old/'original-images',Path(r['original_file']).name)
            if p.is_file(): cache[r['source_url']]=p
        for manifest in [old/'Landing Page'/'assets.json', *old.glob('Stories/*/assets.json')]:
            if not manifest.is_file(): continue
            folder=manifest.parent
            for a in read_json(manifest,[]):
                if a.get('url') and a.get('file'):
                    rel=a.get('original_file') or (a['file'] if a['role']!='thumbnail' else '')
                    if rel:
                        p=child(folder,rel)
                        if p.is_file(): cache.setdefault(a['url'],p)
            meta=read_json(folder/'listing-metadata.json',{})
            k=meta.get('key')
            if k and (k not in index or (folder/'complete.json').is_file()): index[k]=folder
    return index,cache


def find_snapshot(olds):
    for old in olds:
        for p in [old/'Stories'/'original-listing.html',old/'original-page.html',old/'Landing Page'/'original-page.html']:
            if p.is_file(): return p
    return None


def reuse_article(old,folder,assets,prefix):
    """Reuse validated prior cleaned body and original-size assets without altering source."""
    if not old or not (old/'complete.json').is_file(): return None
    record=read_json(old/'complete.json',{})
    if record.get('kind')=='external redirect' and (old/'external-url.txt').is_file():
        save_text(folder/'external-url.txt',(old/'external-url.txt').read_text());return record
    needed=('story-body.html','original-page.html','article-headline.txt')
    if not all((old/n).is_file() for n in needed): return None
    body=(old/'story-body.html').read_text(encoding='utf-8')
    if not txt(BeautifulSoup(body,'lxml')): return None
    aa=[a for a in read_json(old/'assets.json',[]) if a.get('role') in ('banner','inline')]
    for a in aa:
        if not valid_image(child(old,a['file'])): return None
    # Verify that every locally referenced article image belongs to its manifest.
    old_names={a.get('drupal_filename',Path(a['file']).name) for a in aa}
    for im in BeautifulSoup(body,'lxml').select('img[src]'):
        src=im['src']
        if not src.startswith('/sites/default/files/assets/') or unquote(src.rsplit('/',1)[-1]) not in old_names: return None
    for i,a in enumerate(aa,1):
        role=a['role'];src=child(old,a['file']);dest=folder if role=='banner' else folder/'inline-images';dest.mkdir(exist_ok=True)
        p=dest/(prefix+('-banner' if role=='banner' else f'-inline-{i:03d}')+src.suffix.lower())
        shutil.copyfile(src,p);assets.append(asset(role,p,folder,a.get('url',''),a.get('alt','')))
        name=a.get('drupal_filename') or src.name
        body=re.sub(r'/sites/default/files/assets/(?:Newsletter|[Nn]ews)/'+re.escape(quote(name))+r'(?=["\'\s<]|$)',lambda _:DRUPAL+quote(p.name),body)
        if quote(name)!=name:
            body=body.replace('/sites/default/files/assets/Newsletter/'+name,DRUPAL+quote(p.name))
    for n in ('original-page.html','article-headline.txt'): shutil.copyfile(old/n,folder/n)
    save_text(folder/'story-body.html',body);save_text(folder/'local-preview.html',preview(body,assets,folder))
    return record


def download_story(ctx,page,r,folder,prefix,cache,old,args):
    issues=[];assets=[];record={k:r.get(k,'') for k in ('key','headline','summary','url','kind','section')}
    record.update(folder=folder.name,status='in progress',date='',byline='',issues='')
    record.update({k:r.get(k,'') for k in DATE_FIELDS})
    for k,n in [('headline','headline.txt'),('summary','summary.txt'),('url','source-url.txt'),('section','section.txt')]: save_text(folder/n,r.get(k,''))
    dump(folder/'listing-metadata.json',r)
    try:
        try:
            assets.append(thumbnail(ctx,r,folder,prefix,cache))
        except Blocked: raise
        except Exception as e: issues.append('Thumbnail: '+str(e))
        if r['kind']=='internal':
            reused=reuse_article(old,folder,assets,prefix)
            if reused:
                if 'Custom layout' in reused.get('issues','') or 'Custom article' in reused.get('issues',''): issues.append('Custom article: review reused content')
                record.update(kind=reused.get('kind','internal'),date=reused.get('date',''),byline=reused.get('byline',''))
                print('  Reused saved article',flush=True)
            else:
                raw=navigate(page,r['url']);actual=page.url
                if urlsplit(actual).hostname not in HOSTS:
                    record['kind']='external redirect';save_text(folder/'external-url.txt',actual)
                else:
                    save_text(folder/'original-page.html',raw)
                    try: title,date,byline,body,images=article(raw,actual)
                    except ValueError:
                        if not args.article_selector: raise
                        doc=BeautifulSoup(raw,'lxml');body,sel=content_root(doc,args.article_selector,False)
                        title=txt(doc.select_one('#ContentPageName h1') or doc.find('h1'));date=txt(doc.select_one('.newsDate'));byline=''
                        images=[(im,src_of(im,actual),'inline') for im in body.select('img') if src_of(im,actual)]
                        issues.append('Custom article: review '+sel)
                    record.update(date=date,byline=byline);save_text(folder/'article-headline.txt',title)
                    for i,(im,url,role) in enumerate(images,1):
                        try:
                            p=fetch_asset(ctx,url,folder if role=='banner' else folder/'inline-images',prefix+('-banner' if role=='banner' else f'-inline-{i:03d}'),cache)
                            assets.append(asset(role,p,folder,url,im.get('alt','')));im['src']=DRUPAL+quote(p.name)
                        except Blocked: raise
                        except Exception as e: issues.append(f'Image {i}: {e}');im['src']=url
                    body_html=clean(body,actual);save_text(folder/'story-body.html',body_html);save_text(folder/'local-preview.html',preview(body_html,assets,folder))
            if record['kind']=='internal':
                if not record['date'] and not record.get('published_date'): issues.append('Publication date not provided')
                if not any(a['role']=='banner' for a in assets): issues.append('No confirmed banner; review original')
        elif r['kind']=='external': save_text(folder/'external-url.txt',r['url'])
        else: issues.append('No story link in listing')
        record['status']='review' if issues else 'complete'
    except Blocked as e:
        record['status']='blocked';issues.append(str(e))
    except Exception as e:
        record['status']='error';issues.append(str(e))
    if not record.get('published_date') and record.get('date'):
        parts=publication_parts(record['date'])
        if parts:
            parts['published_source']='article';record.update(parts)
    if record.get('published_date'):
        write_publication(folder,record)
    record['issues']='; '.join(issues)
    dump(folder/'assets.json',assets);save_text(folder/'story-details.txt','\n'.join(f'{k}: {v}' for k,v in record.items()))
    if record['status'] in ('complete','review') and not any(i.startswith(('Thumbnail:','Image ','No story link')) for i in issues): dump(folder/'complete.json',record)
    return record


def run_stories(ctx,page,root,rows,prefix,cache,old_index,args):
    tracker=root/'migration-tracker.csv';records={r['key']:r for r in read_csv(tracker)}
    # Stable existing IDs, even when an inventory is reordered or edited.
    used={int(m.group(1)) for r in records.values() if (m:=re.match(r'^(\d+) - ',r['folder']))}
    used.update(int(m.group(1)) for p in root.iterdir() if (m:=re.match(r'^(\d+) - ',p.name)))
    for n,r in enumerate(rows,1):
        if r.get('include','yes')!='yes' or (args.limit and n>args.limit) or (args.stories and n not in args.stories): continue
        previous=records.get(r['key'])
        if previous: name=previous['folder']
        else:
            ident=n if n not in used else max(used,default=0)+1;used.add(ident);name=f'{ident:03d} - {slug(r["headline"])}'
        folder=child(root,name)
        if (folder/'complete.json').is_file():
            print('Skipping',name,flush=True)
            if not previous: records[r['key']]=read_json(folder/'complete.json');csv_save(tracker,list(records.values()),FIELDS_TRACK)
            continue
        if folder.exists() and not args.retry:
            print('Partial story retained:',name,'(use --retry to retry)',flush=True);continue
        number=name.split(' - ',1)[0];tag=prefix+'-'+(number if NEWS else hashlib.sha256(r['key'].encode()).hexdigest()[:10])
        print(f'[{number}] {r["headline"]}',flush=True)
        with tempfile.TemporaryDirectory(prefix='.story-',dir=root) as tmp:
            stage=Path(tmp)/name;stage.mkdir()
            rec=download_story(ctx,page,r,stage,tag,cache,old_index.get(r['key']),args)
            if folder.exists():
                vault=root/'.previous-attempts';vault.mkdir(exist_ok=True)
                previous_folder=vault/(name+'-'+str(time.time_ns()));folder.rename(previous_folder)
                try: stage.rename(folder)
                except BaseException: previous_folder.rename(folder);raise
            else: stage.rename(folder)
            # Replace temporary cache locations after the atomic directory move.
            for u,p in list(cache.items()):
                if p.is_relative_to(stage): cache[u]=folder/p.relative_to(stage)
        records[r['key']]=rec;csv_save(tracker,list(records.values()),FIELDS_TRACK)
        print(rec['status'],rec['issues'],flush=True)
        if rec['status']=='blocked': raise Blocked(rec['issues'])
        time.sleep(args.delay)
    return records


def landing(ctx,edition,story_root,raw,base,selector,rows,records,cache,prefix,retry=False,refresh=False):
    """Preserve the entire content root in source order, not just detected articles."""
    target=edition/'Landing Page'
    # Never overwrite a previous landing backup. Each standardized edition can resume independently.
    if (target/'landing-complete.json').is_file() and not refresh: print('Skipping completed landing',edition.name);return
    if target.exists() and not (retry or refresh): raise ValueError('Partial landing directory exists; use --retry: '+str(target))
    doc=BeautifulSoup(raw,'lxml');node=doc.select_one(selector)
    if not node: raise ValueError('Landing container not found: '+selector)
    with tempfile.TemporaryDirectory(prefix='.landing-',dir=edition) as tmp:
        stage=Path(tmp)/'Landing Page';stage.mkdir();images=stage/'images';images.mkdir()
        save_text(stage/'original-page.html',raw);save_text(stage/'captured-content.html',node.decode_contents())
        title=txt(doc.select_one('#ContentPageName h1') or doc.title);save_text(stage/'title.txt',title);save_text(stage/'source-url.txt',base)
        # Extract navigation and all source links before cleaning, including non-story links.
        links=[dict(link_text=txt(a),url=absolute(base,a.get('href'))) for a in node.select('a[href]') if a.get('href')]
        csv_save(stage/'links.csv',links,['link_text','url']);dump(stage/'navigation.json',[x for x in links if x['url'] not in {r['url'] for r in rows}])
        headings=[dict(level=h.name,heading=txt(h)) for h in node.select('h1,h2,h3,h4,h5,h6')];csv_save(stage/'headings.csv',headings,['level','heading'])
        assets=[];issues=[];byurl={};thumbs={r['thumbnail_url']:r for r in rows if r.get('include','yes')=='yes' and r['thumbnail_url']}
        for t in node.find_all(string=lambda s:isinstance(s,Comment)): t.extract()
        # Legacy duplicates its header logo for desktop and mobile. Keep one.
        desktop=node.select_one('.pgn-containertoplogo')
        for mobile in node.select('.pgn-headersmall'):
            if desktop and mobile.find('img') and src_of(desktop,base)==src_of(mobile.find('img'),base): mobile.decompose()
        for t in node.select('script,style,form,template,noscript,input,button,object,embed,[hidden],.adminOnly,.imodAdmin'): t.decompose()
        # CSS image backgrounds are converted to ordinary images before stripping styles.
        for t in [node]+node.select('[style]'):
            m=re.search(r'url\(\s*["\']?([^\)"\']+)',t.get('style',''))
            if m:
                im=doc.new_tag('img',src=m.group(1).strip(),alt='');t.insert(0,im)
        for im in node.select('img'):
            url=src_of(im,base)
            if not url: issues.append('Image without URL');continue
            if url in byurl: im['src']=DRUPAL+quote(byurl[url].name);continue
            role='thumbnail' if url in thumbs else 'landing'
            try:
                if role=='thumbnail':
                    r=thumbs[url];rec=records.get(r['key'],{});existing=None
                    if rec.get('folder'):
                        story=child(story_root,rec['folder'])
                        for a in read_json(story/'assets.json',[]):
                            if a.get('role')=='thumbnail' and a.get('url')==url:
                                candidate=child(story,a['file'])
                                if valid_image(candidate) and image_size(candidate)==(600,600): existing=candidate;break
                    if existing:
                        p=images/existing.name;shutil.copyfile(existing,p)
                    else:
                        a=thumbnail(ctx,r,stage,prefix+'-'+hashlib.sha256(r['key'].encode()).hexdigest()[:10],cache)
                        p=images/a['drupal_filename'];(stage/a['file']).rename(p)
                    assets.append(asset(role,p,stage,url,im.get('alt',''),width=600,height=600))
                else:
                    p=fetch_asset(ctx,url,images,prefix+'-landing-'+str(len(assets)+1).zfill(3),cache)
                    assets.append(asset(role,p,stage,url,im.get('alt','')))
                byurl[url]=p;im['src']=DRUPAL+quote(p.name)
            except Blocked: raise
            except Exception as e: issues.append(url+': '+str(e));im['src']=url
        # Preserve content semantics but remove custom template layout. Keep buttons as readmore.
        for a in node.select('a[href]'):
            if GENERIC.match(txt(a)): a['class']=['readmore']
        body=clean(node,base)
        save_text(stage/'newsletter-body.html',body);save_text(stage/'local-preview.html',preview(body,assets,stage));dump(stage/'assets.json',assets);dump(stage/'landing-issues.json',issues)
        if not issues: dump(stage/'landing-complete.json',dict(stories=len(thumbs),assets=len(assets),url=base))
        if target.exists():
            vault=edition/'.previous-attempts';vault.mkdir(exist_ok=True)
            old=vault/('Landing Page-'+str(time.time_ns()));target.rename(old)
            try: stage.rename(target)
            except BaseException: old.rename(target);raise
        else: stage.rename(target)
        for u,p in list(cache.items()):
            if p.is_relative_to(stage): cache[u]=target/p.relative_to(stage)
    print(f'Landing page: {len(assets)} assets, {len(issues)} issues',flush=True)


def prepare(ctx,page,root,entry,args,edition_keys):
    base=entry['url'];pid=parse_qs(urlsplit(base).query).get('pgid',[''])[0]
    if not pid.isdigit() or urlsplit(base).hostname not in HOSTS or urlsplit(base).scheme!='https': raise ValueError('Expected Pitt iModules HTTPS listing URL with pgid')
    if NEWS:
        edition=root;story_root=root;olds=[];prefix=MODE
        source=Path(args.source)/GROUP/'original-listing.html'
        fallback=HERE/(MODE+'-news-test.html')
        saved=source if source.is_file() else fallback if fallback.is_file() else None
    else:
        edition=root/(slug(entry['edition'])+' - '+pid);story_root=edition/'Stories';olds=source_editions(Path(args.source),pid);prefix=MODE+'-'+pid;saved=find_snapshot(olds)
    story_root.mkdir(parents=True,exist_ok=True);snapshot=story_root/'original-listing.html';inventory_path=story_root/'story-inventory.csv'
    if not snapshot.exists():
        if args.listing: raw=args.listing.read_text(encoding='utf-8')
        elif saved: raw=saved.read_text(encoding='utf-8')
        else:
            raw=navigate(page,base)
            if urlsplit(page.url).hostname not in HOSTS: raise ValueError('Unexpected listing redirect')
        save_text(snapshot,raw)
    raw=snapshot.read_text(encoding='utf-8')
    if NEWS:
        rows=inventory(raw,base,args.date_selector);excluded=[];selector='';
        for r in rows: r.update(section='Featured Stories' if r['featured'] else 'News',confidence='original news card',include='yes')
    else:
        rows,excluded,selector=(discover_legacy if MODE=='legacy' else discover_chancellor)(raw,base,args.selector)
        rows=[r for r in rows if r['key'] not in edition_keys]
    if not rows or not any(r.get('include')=='yes' for r in rows): raise ValueError('No stories detected; inspect original-listing.html')
    if not inventory_path.exists() or args.rediscover:
        csv_save(inventory_path,rows,FIELDS_INV);dump(story_root/'inventory.json',rows);dump(story_root/'excluded-links.json',excluded)
    else: rows=read_csv(inventory_path)
    print(f'{GROUP} / {entry.get("edition","")}: {sum(r["include"]=="yes" for r in rows)} selected stories, {sum(r["include"]!="yes" for r in rows)} review links',flush=True)
    if args.inventory_only: return
    if not NEWS and any(r.get('confidence','').startswith('Legacy fallback') for r in rows) and not args.selector:
        raise ValueError('Legacy fallback inventory requires review; rerun with --selector for the confirmed content root')
    old_index,cache=old_story_index(olds)
    records={r['key']:r for r in read_csv(story_root/'migration-tracker.csv')}
    if not args.landing_only:
        records=run_stories(ctx,page,story_root,rows,prefix,cache,old_index,args)
    if not NEWS: landing(ctx,edition,story_root,raw,base,selector,rows,records,cache,prefix,args.retry,args.rediscover)
    # Missing dates and banners are review notes, not blocking errors. Missing images or bodies are incomplete.
    pending=[]
    if not args.landing_only:
        selected=[r for n,r in enumerate(rows,1) if r.get('include','yes')=='yes' and (not args.limit or n<=args.limit) and (not args.stories or n in args.stories)]
        for r in selected:
            rec=records.get(r['key'],{})
            if not rec.get('folder') or not (child(story_root,rec['folder'])/'complete.json').is_file(): pending.append(r['headline'])
        print(f'Story backup: {len(selected)-len(pending)} of {len(selected)} selected stories have completion markers.',flush=True)
    if not NEWS and not (edition/'Landing Page'/'landing-complete.json').is_file(): pending.append('Landing Page')
    if pending: raise ValueError(f'{len(pending)} incomplete items: '+ '; '.join(pending)+'. Inspect tracker / landing issues; use --retry.')



def dates_only(args, root):
    """Fetch fresh listing only; match existing tracker IDs; no story downloads."""
    tracker=root/'migration-tracker.csv'
    records=read_csv(tracker)
    if not records: raise ValueError('Existing migration-tracker.csv not found or empty: '+str(tracker))
    base=SITES[MODE][1]
    if args.listing:
        raw=args.listing.read_text(encoding='utf-8-sig')
    else:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chrome',headless=False)
            try:
                page=browser.new_page();raw=navigate(page,base)
                if urlsplit(page.url).hostname not in HOSTS: raise ValueError('Unexpected listing redirect')
            finally: browser.close()
    rows=inventory(raw,base,args.date_selector)
    if not rows: raise ValueError('No recognized news cards in fresh listing')
    bykey={r['key']:r for r in rows if r['url']}
    counts={k:sum(r['key']==k for r in records) for k in {r['key'] for r in records}}
    report=[]; ready=[]
    for r in records:
        k=r['key']; match=bykey.get(k); data={}
        folder=child(root,r['folder']) if r.get('folder') else None
        if counts[k]!=1: status='duplicate archive key'
        elif not folder or not folder.is_dir(): status='missing story folder'
        elif not match: status='not on current listing'
        elif not match.get('published_date'): status='date not found or ambiguous'
        else:
            data={k:match.get(k,'') for k in DATE_FIELDS}
            if not data['published_time']: status='date only; time missing'
            else: status='ready'
            ready.append((folder,data))
        report.append(dict(key=k,headline=r.get('headline',''),url=r.get('url',''),folder=r.get('folder',''),status=status,**data))
        print(status.upper(), '|', data.get('published_date',''), data.get('published_time',''), '|', r.get('headline',''),flush=True)
    print(f'\nListing: {len(rows)} cards; archive: {len(records)} stories; dates matched: {len(ready)}; date and time matched: {sum(bool(d.get("published_time")) for _,d in ready)}',flush=True)
    if args.dry_run:
        print('Preview only. No files written.');return
    if not ready: raise ValueError('No dates matched. No files written. Check the field markup or use --date-selector.')
    for folder,data in ready:
        # Never replace a previously captured time with an incomplete date-only value.
        existing=read_json(folder/'publication.json',{})
        if existing.get('published_time') and not data.get('published_time'): continue
        write_publication(folder,data)
    csv_save(root/'publication-dates.csv',report,['key','headline','url','folder','status']+DATE_FIELDS)
    print('Publication metadata saved. Existing article bodies, images, trackers and checksums unchanged. Nothing published.',flush=True)


def main():
    p=argparse.ArgumentParser(description=f'Standardized backup: {GROUP}')
    p.add_argument('--output','--root',type=Path,default=DEFAULT_OUTPUT)
    p.add_argument('--source',type=Path,default=DEFAULT_SOURCE,help='Read-only previous archive')
    p.add_argument('--listing',type=Path,help='Use a saved live HTML listing (not a Chrome resource-rewritten page)')
    p.add_argument('--urls',type=Path,help='Newsletter CSV: group,edition,url; optional kind column')
    p.add_argument('--edition',help='Only this newsletter page ID')
    p.add_argument('--selector',help='Override newsletter landing selector')
    p.add_argument('--article-selector',help='Explicit custom article selector for reviewed special layouts')
    g=p.add_mutually_exclusive_group();g.add_argument('--dates-only',action='store_true',help='Backfill publication timestamps only, using fresh listing');g.add_argument('--inventory-only',action='store_true');g.add_argument('--landing-only',action='store_true');g.add_argument('--download','--all',action='store_true');g.add_argument('--limit',type=int);g.add_argument('--stories',type=int,nargs='+')
    p.add_argument('--retry',action='store_true',help='Retry incomplete items; preserve previous attempts in .previous-attempts');p.add_argument('--rediscover',action='store_true');p.add_argument('--delay',type=float,default=2)
    p.add_argument('--date-selector',help='Explicit CSS selector inside each news card for publication date/time')
    p.add_argument('--dry-run',action='store_true',help='Preview date matches without writing files (requires --dates-only)')
    args=p.parse_args();args.output=args.output.expanduser().resolve();args.source=args.source.expanduser().resolve()
    if args.delay<1 or (args.limit is not None and args.limit<1) or (args.stories and min(args.stories)<1): p.error('Use delay >= 1 and positive story numbers')
    if NEWS and args.landing_only: p.error('Landing-only applies to newsletters')
    root=args.output/GROUP
    if args.dry_run and not args.dates_only: p.error('--dry-run requires --dates-only')
    if args.dates_only:
        if not NEWS: p.error('--dates-only applies to Giving and Alumni news')
        if args.rediscover or args.retry: p.error('--dates-only does not use --retry or --rediscover')
        dates_only(args,root);return
    # Existing cleaned news archives must stay byte-for-byte intact, including checksums and excluded stories.
    protected=HERE/'Pitt News Backup'
    if args.output.is_relative_to(protected.resolve()) and args.output!=protected.resolve(): p.error('Choose an output outside the existing news archive')
    if NEWS and ((args.output/'retained-sha256-manifest.csv').exists() or (root/'retained-inventory.json').exists() or ((root/'migration-tracker.csv').exists() and not (root/'.standardized-backup').exists())):
        print('Existing news archive protected. No files changed. To create a new backup use --output "Pitt News Backup - New".');return
    if not NEWS and (args.output.is_relative_to(args.source) or args.source.is_relative_to(args.output) or args.output.is_relative_to(protected.resolve())): p.error('Newsletter output must be separate from both original archives')
    if NEWS:
        entries=[dict(group=GROUP,edition='',url=SITES[MODE][1])]
    else:
        entries=read_csv(args.urls) if args.urls else DEFAULTS
        if any(not e.get('url') or not e.get('group') or not e.get('edition') for e in entries): p.error('CSV requires group,edition,url')
    edition_keys={key(e['url'],'') for e in (DEFAULTS+entries if not NEWS else entries)}
    entries=[e for e in entries if e['group']==GROUP and (not args.edition or parse_qs(urlsplit(e['url']).query).get('pgid',[''])[0]==args.edition)]
    if not entries: p.error('No matching editions')
    if args.listing and len(entries)!=1: p.error('--listing requires one edition')
    root.mkdir(parents=True,exist_ok=True)
    if NEWS: write_once(root/'.standardized-backup','Standardized backup created by this script.\n')
    from playwright.sync_api import sync_playwright
    errors=0
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=False);ctx=browser.new_context();page=ctx.new_page()
        try:
            for e in entries:
                try: prepare(ctx,page,root,e,args,edition_keys)
                except Blocked: raise
                except Exception as exc: errors+=1;print('EDITION ERROR:',e.get('edition',''),exc,flush=True)
                time.sleep(args.delay)
        finally: browser.close()
    print('Finished. Check migration-tracker.csv, story-inventory.csv and landing-issues.json. Nothing published.')
    if errors: sys.exit(1)

if __name__=='__main__':
    try: main()
    except Blocked as exc: print('STOPPED:',exc,file=sys.stderr);sys.exit(2)
