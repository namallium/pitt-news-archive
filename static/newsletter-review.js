'use strict';
(async function(){
 const main=document.getElementById('nl-main'),page=document.body.dataset.nlPage,root=new URL(document.body.dataset.siteRoot,location.href),news=new URL('newsletters/',root),params=new URLSearchParams(location.search);
 const e=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const enc=s=>s.split('/').map(encodeURIComponent).join('/');
 const safe=s=>{try{const u=new URL(s);return ['https:','http:'].includes(u.protocol)&&!u.username&&!u.password}catch(_){return false}};
 const read=async url=>{const r=await fetch(url,{credentials:'same-origin'});if(!r.ok)throw Error('Could not read '+url.pathname+' ('+r.status+')');return r.text()};
 const json=async url=>JSON.parse(await read(url));
 const script=src=>new Promise((resolve,reject)=>{const el=document.createElement('script');el.src=new URL(src,root);el.onload=resolve;el.onerror=()=>reject(Error('Could not load '+src));document.head.append(el)});
 function parse(s){
  const rows=[];let r=[],v='',q=false;
  for(let i=0;i<s.length;i++){const c=s[i];if(c==='"'){if(q&&s[i+1]==='"'){v+='"';i++}else q=!q}else if(c===','&&!q){r.push(v);v=''}else if(c==='\n'&&!q){r.push(v.replace(/\r$/,''));rows.push(r);r=[];v=''}else v+=c}
  if(v||r.length){r.push(v);rows.push(r)}const h=rows.shift();if(!h)throw Error('Empty tracker');h[0]=h[0].replace(/^\uFEFF/,'');return rows.filter(r=>r.length===h.length).map(r=>Object.fromEntries(h.map((k,i)=>[k,r[i]])));
 }
 const archive=m=>new URL(enc('Pitt Newsletter Backup/'+m.group+'/'+m.folder)+'/',root);
 const storyFolder=(m,r)=>new URL('Stories/'+encodeURIComponent(r.folder)+'/',archive(m));
 const storyURL=(m,r)=>{const u=new URL(m.dest+'/story.html',news);u.searchParams.set('key',r.key);return u.href};
 const editionURL=m=>new URL(m.dest+'/index.html',news).href;
 const sid=(m,r)=>'newsletter-'+m.id+'-'+r.key;
 async function load(m){
  const rs=parse(await read(new URL('Stories/migration-tracker.csv',archive(m))));
  if(rs.length!==m.stats.count||new Set(rs.map(r=>r.key)).size!==rs.length||rs.some(r=>!Object.hasOwn(m.stories,r.folder)))throw Error('Tracker and website inventory do not match for '+m.label+'. Regenerate the website inventory.');
  return rs.map((r,i)=>({...r,number:String(i+1).padStart(3,'0'),data:m.stories[r.folder]}));
 }
 function crumbs(m,story){return '<div class="crumb"><a href="'+e(new URL('index.html',root).href)+'">Archive</a> / <a href="'+e(new URL('index.html',news).href)+'">Newsletters</a> / <a href="'+e(new URL(m.groupSlug+'/index.html',news).href)+'">'+e(m.group)+'</a> / '+(story?'<a href="'+e(editionURL(m))+'">'+e(m.label)+'</a> / #'+story.number:e(m.label))+'</div>'}
 function flags(r){return [!r.data.thumb?'Missing thumbnail':'',r.kind==='internal'&&!r.data.body?'Missing article content':'',!r.data.complete&&r.data.thumb&&(r.kind!=='internal'||r.data.body)?'Incomplete backup':''].filter(Boolean)}
 function card(m,r,queue=false){
  const url=storyURL(m,r),thumb=r.data.thumb?new URL(enc(r.data.thumb),storyFolder(m,r)).href:'';
  const flagsText=flags(r).map(s=>'<p class="'+(s==='Missing article content'?'nl-error':'nl-warning')+'">'+e(s)+'</p>').join('');
  return '<article class="news-card" data-search="'+e((m.group+' '+m.label+' '+r.headline+' '+r.summary+' '+r.section).toLowerCase())+'" data-kind="'+(r.kind==='internal'?'internal':'external')+'" data-review="'+(r.data.complete?'verified':'needs')+'"><a class="thumb nl-thumb" href="'+e(url)+'">'+(thumb?'<img loading="lazy" alt="" src="'+e(thumb)+'">':'<span class="placeholder">No saved thumbnail</span>')+'</a><div class="card-content">'+(queue?'<p class="nl-queue-label">'+e(m.group+' · '+m.label)+'</p>':'')+'<div class="meta">#'+r.number+' · '+(r.kind==='internal'?'Internal story':'External link')+' <span class="migration-mark" data-story="'+e(sid(m,r))+'"></span></div>'+flagsText+'<h2><a href="'+e(url)+'">'+e(r.headline)+'</a></h2><p>'+e(r.summary)+'</p><p class="muted small">'+e(r.section)+'</p><a class="text-link" href="'+e(url)+'">Review story →</a></div></article>';
 }
 const toolbar=()=>'<div class="toolbar nl-toolbar"><label>Search<input id="search" type="search" placeholder="Search stories"></label><label>Type<select id="kind"><option value="all">All stories</option><option value="internal">Internal</option><option value="external">External</option></select></label><label>Backup status<select id="review"><option value="all">All backups</option><option value="needs">Needs review</option><option value="verified">Verified</option></select></label><label>Migration status<select id="progress"><option value="all">All</option><option value="todo">Not migrated</option><option value="done">Migrated</option></select></label></div><p id="count" class="muted small nl-count"></p><p id="empty" hidden>No matching stories.</p>';
 const field=(id,label,value='',code=false)=>'<div class="field"><div class="field-head"><label for="'+id+'">'+e(label)+'</label><button data-copy="'+id+'" type="button">Copy '+(code?'HTML':'text')+'</button></div><textarea id="'+id+'" readonly rows="'+(code?12:3)+'"'+(code?' class="code"':'')+'>'+e(value)+'</textarea></div>';
 const panel=(folder,files,body,mode,links={})=>'data-folder="'+e(folder.href)+'" data-files="'+e(JSON.stringify(files))+'" data-body="'+e(body)+'" data-mode="'+mode+'" data-links="'+e(JSON.stringify(links))+'"';
 const source=r=>safe(r.url)?'<p class="nl-source"><a href="'+e(r.url)+'" target="_blank" rel="noopener noreferrer">Open original source ↗</a></p>':'';
 function nav(m,rows,i){return '<div class="story-nav">'+(i>0?'<a href="'+e(storyURL(m,rows[i-1]))+'">← Previous story</a>':'<span></span>')+(i<rows.length-1?'<a href="'+e(storyURL(m,rows[i+1]))+'">Next story →</a>':'<span></span>')+'</div>'}
 try{
  if(page==='review'){
   const catalog=await json(new URL('catalog.json',news));const group=params.get('group');
   const entries=catalog.filter(m=>m.stats.review&&(!group||m.groupSlug===group));
   const results=await Promise.allSettled(entries.map(async c=>{const m=await json(new URL(c.dest+'/edition.json',news));return {m,rows:(await load(m)).filter(r=>!r.data.complete)}}));
   const ok=results.filter(r=>r.status==='fulfilled').map(r=>r.value),failed=results.filter(r=>r.status==='rejected');
   const count=ok.reduce((n,x)=>n+x.rows.length,0);
   main.innerHTML='<div class="crumb"><a href="'+e(new URL('index.html',news).href)+'">Newsletters</a> / Needs review</div><section class="intro"><h1>Stories needing review</h1><p>'+count+' incomplete story backups'+(group?' in this collection':' across both collections')+'. Open any story to see available content and its original source.</p></section>'+(failed.length?'<div class="notice nl-error">'+failed.length+' edition(s) could not load. Review list may be incomplete.</div>':'')+toolbar()+'<div class="news-grid">'+ok.map(({m,rows})=>rows.map(r=>card(m,r,true)).join('')).join('')+'</div>';
   document.getElementById('review').value='needs';
  }else{
   const m=await json(new URL('edition.json',location.href)),rows=await load(m);
   if(page==='edition'){
    const links=Object.fromEntries(rows.filter(r=>safe(r.url)).map(r=>[r.url,storyURL(m,r)]));
    const landing=new URL('Landing%20Page/',archive(m));
    main.innerHTML=crumbs(m)+'<section class="intro"><span class="eyebrow">NEWSLETTER EDITION</span><h1>'+e(m.label)+'</h1><p>'+e(m.group)+' · '+m.stats.count+' archived entries</p></section>'+(m.stats.review?'<div class="notice">'+m.stats.review+' stories need review. <a href="?review=needs">Show incomplete stories →</a></div>':'')+'<section class="reading nl-landing" '+panel(landing,m.landing,'newsletter-body.html','landing',links)+'><h2 class="section-title">Landing page review</h2><details><summary>Show landing page preview</summary><div class="preview-body" data-preview>Loading saved content…</div></details><details><summary>Copy landing page HTML and download images</summary>'+field('landing-code','Newsletter HTML','',true)+'<div data-assets>Loading saved images…</div></details><a class="text-link" href="'+e(new URL('Stories/story-inventory.csv',archive(m)).href)+'" download>Download story inventory CSV ↓</a><p data-error class="nl-warning" hidden></p></section><h2 class="nl-heading">Individual stories</h2>'+toolbar()+'<div class="news-grid">'+rows.map(r=>card(m,r)).join('')+'</div>';
    if(params.get('review')==='needs')document.getElementById('review').value='needs';
   }else if(page==='story'){
    const i=rows.findIndex(r=>r.key===params.get('key'));if(i<0)throw Error('Story not found in this edition.');
    const r=rows[i],external=r.kind!=='internal',f=flags(r),n=nav(m,rows,i);
    document.title=r.headline+' | Pitt News Archive';
    const reading=external?'<div class="notice">External story. Only listing metadata and available images were archived.</div>':r.data.body?'<div class="preview-body" data-preview>Loading saved content…</div>':'<div class="notice nl-error">Article body was not backed up.</div>';
    main.innerHTML=crumbs(m,r)+n+'<div class="article-heading"><div class="meta">'+e(m.group+' · '+m.label+' · Story '+r.number+' · '+(external?'External link':'Internal story')+' · '+r.section)+'</div><h1>'+e(r.headline)+'</h1><p class="subtitle">'+e(r.summary)+'</p>'+source(r)+'<label class="mark-control"><input type="checkbox" data-migrate="'+e(sid(m,r))+'"> Mark as migrated on this browser</label></div>'+(!r.data.complete||r.issues?'<div class="notice">'+(!r.data.complete?'<strong>Needs review: '+e(f.join('; ')||'Incomplete backup')+'</strong><br>':'<strong>Review notes:</strong> ')+e(r.issues||'No completion marker.')+'</div>':'')+'<div class="story-layout" '+panel(storyFolder(m,r),r.data.files,r.data.body?'story-body.html':'','article')+'><section class="reading"><h2 class="section-title">Article preview</h2>'+reading+'<p data-error class="nl-warning" hidden></p></section><aside class="migration"><h2>Copy to Drupal</h2>'+field('title','Article title',r.headline)+field('summary','Summary / subtitle',r.summary)+field('source','Original source URL',r.url)+(external?field('external','External destination URL',r.url):r.data.body?field('article-code','Article HTML','',true):'')+'<h2>Story images</h2><div data-assets>Loading saved images…</div></aside></div>'+n;
   }else throw Error('Unknown review page');
  }
  await script('static/app.js');
  if(document.querySelector('[data-folder]'))await script('static/newsletters.js');
 }catch(err){const notice=document.createElement('div');notice.className='notice nl-error';notice.setAttribute('role','alert');notice.textContent=err.message;const loading=document.getElementById('nl-loading');if(loading)loading.replaceWith(notice);else main.prepend(notice)}
})();
