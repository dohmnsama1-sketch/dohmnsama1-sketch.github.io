'use strict';
export const TOKEN = /[\p{L}\p{N}]+/gu;
const STOP = new Set(['the','and','for','with','what','your','from','into','this','that','using','want','need','have','some','tool','tools','best','good','make','digital','online','service','product','a','an','to','in','is','of','my','how','can','i']);
// Match Arabic queries against explicit catalog keywords, not a generic
// language or "templates" match. Keep the text the buyer typed intact.
function searchForm(text) {
  return String(text ?? '').normalize('NFC').toLowerCase()
    .replace(/[\u0640\u064B-\u065F\u0670]/gu, '')
    .replace(/[إأآٱ]/gu, 'ا');
}
export function tokens(text) {
  return [...searchForm(text).matchAll(TOKEN)].map(m=>m[0])
    .filter(x=>x.length>2&&!STOP.has(x));
}
export function validateCatalog(c) { if(!c || !Array.isArray(c.products))throw Error('Catalog not available');const ids=new Set(); for(const p of c.products){if(!p.id||ids.has(p.id)||!p.title||!p.summary||!p.constraints||!p.use_case||!(p.amount>0)||!['USD','EUR'].includes(p.currency)||p.availability!=='published_at_last_audit'||!isSafeGumroadUrl(p.checkout_url))throw Error('Invalid product catalog');ids.add(p.id)} return c.products; }
export function isSafeGumroadUrl(raw) {try{const u=new URL(raw);return u.protocol==='https:' && (/^(?:[a-z\d-]+\.)?gumroad\.com$/i.test(u.hostname)) && u.pathname.startsWith('/l/');}catch{return false}}
export function buyerUrl(raw) { if(!isSafeGumroadUrl(raw))throw Error('Refusing untrusted seller URL');const u=new URL(raw);u.searchParams.set('utm_source','dohm_agent_catalog');u.searchParams.set('utm_medium','organic_directory');u.searchParams.set('utm_campaign','agent_commerce_20261121');return u.toString(); }
export function rankProducts(products, query, category='all') {
  const list = products.filter(p=>category==='all'||p.category===category);
  const words = tokens(String(query).slice(0,160));
  // Only explicit two-word tags match phrases. A platform name or the
  // word "posts" alone does not imply a request for editable copy.
  const terms = words.map(t => /^ال[ء-ي]/u.test(t) ? t.slice(2) : t);
  const pairs = terms.slice(1).map((word,i)=>terms[i]+' '+word);
  const ts = [...new Set([...words, ...pairs])];
  if (!ts.length) return list.map((p,i)=>({...p,score:0,order:i}));
  return list.map((p,i)=>{
    const tags = new Set((p.keywords||[]).map(searchForm));
    const title = new Set(tokens(p.title+' '+p.use_case));
    const summary = new Set(tokens(p.summary));
    const score = ts.reduce((n,t)=>{
      const keyword = tags.has(t) || (/^ال[ء-ي]/u.test(t) && tags.has(t.slice(2)));
      return n+(keyword?5:0)+(title.has(t)?3:0)+(summary.has(t)?1:0);
    },0);
    return {...p,score,order:i};
  }).filter(p=>p.score>0).sort((a,b)=>b.score-a.score||a.order-b.order);
}
export function createCard(p) {const item=document.createElement('article');item.className='item';const type=document.createElement('small');type.textContent=p.category.replace(/-/g,' ');const h=document.createElement('h2');h.textContent=p.title;const summary=document.createElement('p');summary.textContent=p.summary;const use=document.createElement('p');use.textContent='Useful for: '+p.use_case;const limits=document.createElement('p');limits.className='constraints';limits.textContent='Limits: '+p.constraints;const bottom=document.createElement('div');bottom.className='bottom';const price=document.createElement('span');price.className='price';price.textContent=p.price_label;const a=document.createElement('a');a.className='btn';a.href=buyerUrl(p.checkout_url);a.textContent='View seller';a.target='_blank';a.rel='noopener noreferrer sponsored';a.setAttribute('aria-label','View '+p.title+' on Gumroad');bottom.append(price,a);item.append(type,h,summary,use,limits,bottom);return item;}
export function boot(catalog) {const products=validateCatalog(catalog),input=document.querySelector('#query'),filter=document.querySelector('#category'),grid=document.querySelector('#grid'),status=document.querySelector('#status');input.dir='auto';function draw(){const q=input.value,results=rankProducts(products,q,filter.value);grid.replaceChildren();for(const p of results)grid.append(createCard(p));if(!results.length){const s=document.createElement('p');s.className='empty';s.textContent='No matching product. Try simpler terms or browse all categories.';grid.append(s)}status.textContent=results.length+' published product'+(results.length===1?'':'s')+' shown. Prices verified at last catalog update; review seller checkout.';}input.addEventListener('input',draw);filter.addEventListener('change',draw);document.querySelectorAll('[data-query]').forEach(b=>b.addEventListener('click',()=>{input.value=b.dataset.query;filter.value='all';draw();input.focus()}));const params=new URLSearchParams(location.search);let q=params.get('q');if(q){input.value=q.slice(0,160)}draw();}
if(typeof document!=='undefined'){fetch('./catalog.json',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('Catalog request failed ('+r.status+')');return r.json()}).then(boot).catch(()=>{const s=document.querySelector('#status');s.textContent='The catalog is temporarily unavailable. No checkout links are shown.';s.style.color='#ffd9a0';});}

