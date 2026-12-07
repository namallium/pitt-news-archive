'use strict';
for(const panel of document.querySelectorAll('[data-folder]')){
 const folder=new URL(panel.dataset.folder,location.href),files=new Set(JSON.parse(panel.dataset.files)),mode=panel.dataset.mode,links=JSON.parse(panel.dataset.links||'{}');
 const preview=panel.querySelector('[data-preview]'),gallery=panel.querySelector('[data-assets]'),err=panel.querySelector('[data-error]'),code=panel.querySelector('textarea.code');
 const url=p=>new URL(p.split('/').map(encodeURIComponent).join('/'),folder).href;
 const get=async p=>{if(!files.has(p))throw Error('Missing archived file: '+p);const r=await fetch(url(p),{credentials:'same-origin'});if(!r.ok)throw Error('Could not read '+p+' ('+r.status+')');return r.text()};
 const add=(p,t,s)=>{const e=document.createElement(t);e.textContent=s;p.append(e);return e};
 const safeLink=s=>{try{const u=new URL(s);return ['http:','https:','mailto:','tel:'].includes(u.protocol)&&!u.username&&!u.password}catch(e){return false}};
 const tags=new Set('p div span section article h1 h2 h3 h4 h5 h6 strong b em i u br hr ul ol li table tbody thead tfoot tr td th blockquote a img figure figcaption sup sub'.split(' '));
 const ignored=new Set('script style form input button iframe object embed svg template noscript link meta base head audio video source'.split(' '));
 function clean(raw,assets,show){
  const t=document.createElement('template');t.innerHTML=raw;const out=document.createElement('div'),map=new Map(assets.map(a=>[a.drupal_filename,a]));
  function walk(n,p){
   if(n.nodeType===3){p.append(document.createTextNode(n.textContent));return}if(n.nodeType!==1)return;
   const tag=n.localName;if(ignored.has(tag)){if(['iframe','video','audio'].includes(tag))add(p,'p','[Embedded media: review original source]');return}
   if(!tags.has(tag)){for(const c of n.childNodes)walk(c,p);return}
   if(tag==='img'){let name=(n.getAttribute('src')||'').split('/').pop().split(/[?#]/)[0];try{name=decodeURIComponent(name)}catch(e){}const a=map.get(name);if(!a){add(p,'span','[Image unavailable: '+(n.getAttribute('alt')||name)+']').className='missing-image';return}
    const im=document.createElement('img');im.setAttribute('src',show?url(a.file):'/sites/default/files/assets/Newsletter/'+encodeURIComponent(a.drupal_filename));im.alt=n.getAttribute('alt')||a.alt||'';im.setAttribute('style','max-width:100%;height:auto;');p.append(im);return}
   const el=document.createElement(tag);
   if(tag==='a'){const href=n.getAttribute('href')||'',legacy=/^https?:\/\/(?:www\.)?(?:giveto|alumni)\.pitt\.edu(?:\/|$)/i.test(href);
    if(show&&mode==='landing'&&Object.prototype.hasOwnProperty.call(links,href))el.setAttribute('href',links[href]);
    else if(safeLink(href)&&!(mode==='article'&&legacy)){el.setAttribute('href',href);if(show){el.target='_blank';el.rel='noopener noreferrer'}}
    else if(href.startsWith('#'))el.setAttribute('href',href);
    else{for(const c of n.childNodes)walk(c,p);return}
    if((n.getAttribute('class')||'').split(/\s+/).includes('readmore'))el.className='readmore';
   }
   if(tag==='td'||tag==='th')for(const k of ['colspan','rowspan'])if(/^[1-9]\d?$/.test(n.getAttribute(k)||''))el.setAttribute(k,n.getAttribute(k));
   if(['div','span','p'].includes(tag)&&(n.getAttribute('class')||'').split(/\s+/).includes('caption'))el.className='caption';
   for(const c of n.childNodes)walk(c,el);p.append(el)
  }
  for(const n of t.content.childNodes)walk(n,out);return out
 }
 (async()=>{
  let assets=[];if(files.has('assets.json')){const a=JSON.parse(await get('assets.json'));if(!Array.isArray(a))throw Error('Invalid image manifest');assets=a.filter(x=>x&&typeof x.file==='string'&&typeof x.drupal_filename==='string'&&files.has(x.file)&&!x.file.split('/').some(y=>y==='..'||y==='.')&&/^[^/\\]+$/.test(x.drupal_filename))}
  if(gallery){gallery.replaceChildren();if(!assets.length)add(gallery,'p','No saved images.');for(const a of assets){const row=document.createElement('div');row.className='asset';if(/\.(png|jpe?g|webp|gif|avif)$/i.test(a.file)){const im=document.createElement('img');im.src=url(a.file);im.alt=a.alt||'';im.loading='lazy';row.append(im)}const d=document.createElement('div');add(d,'strong',a.role||'Image');add(d,'span',a.drupal_filename).className='filename';const l=add(d,'a','Download image ↓');l.className='text-link';l.href=url(a.file);l.download=a.drupal_filename;row.append(d);gallery.append(row)}}
  if(panel.dataset.body){const raw=await get(panel.dataset.body);if(preview)preview.replaceChildren(...clean(raw,assets,true).childNodes);if(code)code.value=clean(raw,assets,false).innerHTML}
 })().catch(e=>{if(err){err.hidden=false;err.textContent=e.message}if(preview&&preview.textContent.startsWith('Loading'))preview.textContent='Saved preview unavailable.';if(gallery&&gallery.textContent.startsWith('Loading'))gallery.textContent='Saved images unavailable.'})
}
