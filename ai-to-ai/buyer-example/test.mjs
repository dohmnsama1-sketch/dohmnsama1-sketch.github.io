import test from 'node:test';
import assert from 'node:assert/strict';
import {checkedChallenge,ROUTES,permittedService,quoteFromHeadersOrBody,readBoundedJson,readSettledJson,requirePaymentReceipt,validateQuote} from './buyer.mjs';
const good={x402Version:2,resource:{url:'https://tutevpsjeewjulryvvdo.supabase.co/functions/v1/x402-email-verify-evidence'},accepts:[{scheme:'exact',network:'eip155:8453',amount:'1000',asset:'0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913',payTo:'0xcfFC976906D38aA752937C9785Ed4f3FD046a946'}]};
const clone=x=>JSON.parse(JSON.stringify(x));
test('valid single correct quote',()=>assert.equal(validateQuote(good,ROUTES.email).usd,.001));
test('correct case insensitive wallet',()=>assert.equal(validateQuote(good,ROUTES.email).atomic,'1000'));
test('one service route allowlisted',()=>assert.equal(permittedService('email'),ROUTES.email));
test('rejects unsupported service',()=>assert.throws(()=>permittedService('evil'),/Unknown/));
test('rejects Object.prototype key',()=>assert.throws(()=>permittedService('__proto__'),/Unknown/));
test('rejects redirected payTo',()=>{const x=clone(good);x.accepts[0].payTo='0x0000000000000000000000000000000000000000';assert.throws(()=>validateQuote(x,ROUTES.email),/mismatch/)});
test('rejects wrong network',()=>{const x=clone(good);x.accepts[0].network='eip155:1';assert.throws(()=>validateQuote(x,ROUTES.email),/mismatch/)});
test('rejects wrong asset',()=>{const x=clone(good);x.accepts[0].asset='0x0000000000000000000000000000000000000000';assert.throws(()=>validateQuote(x,ROUTES.email),/mismatch/)});
test('rejects huge amount',()=>{const x=clone(good);x.accepts[0].amount='100000000';assert.throws(()=>validateQuote(x,ROUTES.email),/maximum/)});
test('rejects price higher than service',()=>{const x=clone(good);x.accepts[0].amount='3000';assert.throws(()=>validateQuote(x,ROUTES.email),/maximum/)});
test('rejects negative amount',()=>{const x=clone(good);x.accepts[0].amount='-1';assert.throws(()=>validateQuote(x,ROUTES.email),/Invalid/)});
test('rejects zero amount',()=>{const x=clone(good);x.accepts[0].amount='0';assert.throws(()=>validateQuote(x,ROUTES.email),/maximum/)});
test('rejects two accept branches',()=>{const x=clone(good);x.accepts.push(x.accepts[0]);assert.throws(()=>validateQuote(x,ROUTES.email),/shape/)});
test('rejects unsupported scheme',()=>{const x=clone(good);x.accepts[0].scheme='upto';assert.throws(()=>validateQuote(x,ROUTES.email),/mismatch/)});
test('accepts quote bound to requested resource URL',()=>assert.equal(validateQuote(good,ROUTES.email).service,ROUTES.email.slug));
test('rejects missing payment resource URL',()=>{const x=clone(good);delete x.resource;assert.throws(()=>validateQuote(x,ROUTES.email),/resource URL mismatch/)});
test('rejects payment resource URL for a different endpoint',()=>{const x=clone(good);x.resource.url='https://tutevpsjeewjulryvvdo.supabase.co/functions/v1/x402-safe-web-read';assert.throws(()=>validateQuote(x,ROUTES.email),/resource URL mismatch/)});
test('rejects malformed 402 payload',()=>assert.throws(()=>quoteFromHeadersOrBody(null,{error:'payment_required'}),/Expected/));
test('reads correctly encoded 402 header',()=>assert.equal(quoteFromHeadersOrBody(Buffer.from(JSON.stringify(good)).toString('base64'),null).accepts[0].amount,'1000'));
test('fails on invalid 402 header',()=>assert.throws(()=>quoteFromHeadersOrBody('!',good),/Malformed/));
test('rejects custom max cap',()=>assert.throws(()=>validateQuote(good,ROUTES.email,{maxAtomic:500n}),/maximum/));

const settled={success:true,transaction:'0x'+'a'.repeat(64),network:'eip155:8453',payer:'0x'+'b'.repeat(40)};
const receipt=x=>Buffer.from(JSON.stringify(x)).toString('base64');
test('accepts successful Base settlement receipt',()=>assert.equal(requirePaymentReceipt(receipt(settled)).transaction,settled.transaction));
test('rejects missing payment response receipt',()=>assert.throws(()=>requirePaymentReceipt(null),/missing payment-response receipt/));
test('rejects oversized payment response receipt',()=>assert.throws(()=>requirePaymentReceipt('x'.repeat(40001)),/exceeds limits/));
test('rejects malformed payment response receipt',()=>assert.throws(()=>requirePaymentReceipt('!'),/Malformed/));
test('rejects failed settlement receipt',()=>assert.throws(()=>requirePaymentReceipt(receipt({...settled,success:false,errorReason:'insufficient_funds'})),/did not report success/));
test('rejects settlement receipt from wrong network',()=>assert.throws(()=>requirePaymentReceipt(receipt({...settled,network:'eip155:1'})),/network mismatch/));
test('rejects invalid settlement transaction hash',()=>assert.throws(()=>requirePaymentReceipt(receipt({...settled,transaction:'0x1234'})),/transaction hash/));
test('rejects invalid settlement payer',()=>assert.throws(()=>requirePaymentReceipt(receipt({...settled,payer:'not-an-address'})),/payer is invalid/));
test('accepts receipt bound to signing wallet',()=>assert.equal(requirePaymentReceipt(receipt(settled),'eip155:8453',settled.payer).payer,settled.payer));
test('rejects receipt for a different payer',()=>assert.throws(()=>requirePaymentReceipt(receipt(settled),'eip155:8453','0x'+'c'.repeat(40)),/does not match signing wallet/));

test('reads bounded payment quote JSON',async()=>assert.deepEqual(await readBoundedJson(new Response(JSON.stringify({ok:true})),64,'Payment quote'),{ok:true}));
test('rejects declared oversized payment quote',async()=>await assert.rejects(readBoundedJson(new Response('{}',{headers:{'content-length':'65'}}),64,'Payment quote'),/Payment quote exceeds 64 bytes/));
test('rejects actual oversized payment quote',async()=>await assert.rejects(readBoundedJson(new Response('x'.repeat(65)),64,'Payment quote'),/Payment quote exceeds 64 bytes/));
test('rejects invalid UTF-8 payment quote',async()=>await assert.rejects(readBoundedJson(new Response(new Uint8Array([0xff])),64,'Payment quote'),/Payment quote is not valid UTF-8/));
test('rejects malformed payment quote JSON',async()=>await assert.rejects(readBoundedJson(new Response('not-json'),64,'Payment quote'),/Payment quote is not valid JSON/));

const paidTx='0x'+'d'.repeat(64);
test('reads bounded JSON after settlement',async()=>assert.deepEqual(await readSettledJson(new Response(JSON.stringify({ok:true})),paidTx),{ok:true}));
test('rejects malformed paid JSON after settlement with no-retry warning',async()=>await assert.rejects(readSettledJson(new Response('not-json'),paidTx),/Settlement already reported success.*not valid JSON.*do not retry automatically/));
test('rejects oversized paid output after settlement with no-retry warning',async()=>await assert.rejects(readSettledJson(new Response('x'.repeat(33)),paidTx,32),/Settlement already reported success.*exceeds 32 bytes.*do not retry automatically/));
test('rejects oversized payment-required header',()=>assert.throws(()=>quoteFromHeadersOrBody('x'.repeat(40001),good),/exceeds limits/));

function fragments(chunks,options={}) {
  const state={reads:0,cancelled:false};
  const stream=new ReadableStream({
    pull(controller){
      if(state.reads===chunks.length)return controller.close();
      controller.enqueue(chunks[state.reads++]);
    },
    cancel(){state.cancelled=true}
  },{highWaterMark:0});
  return {state,response:new Response(stream,options)};
}
test('stop at first excess chunk after settlement and preserve transaction',async()=>{
  const {state,response}=fragments(Array.from({length:50},()=>new Uint8Array(32)));
  await assert.rejects(readSettledJson(response,paidTx,64),error=>
    error.message.includes(paidTx)&&/exceeds 64 bytes.*do not retry automatically/.test(error.message));
  assert.deepEqual(state,{reads:3,cancelled:true});
  assert.equal(response.body.locked,false);
});
test('preflight oversized content length cancels before the first read',async()=>{
  const {state,response}=fragments([new Uint8Array(5)],{headers:{'content-length':'5'}});
  await assert.rejects(readBoundedJson(response,4),/exceeds/);
  assert.deepEqual(state,{reads:0,cancelled:true});
});
test('ignore underreported lengths and enforce the actual byte cap',async()=>{
  const {state,response}=fragments([new Uint8Array(6),new Uint8Array(1)],{headers:{'content-length':'1'}});
  await assert.rejects(readBoundedJson(response,5),/exceeds/);
  assert.deepEqual(state,{reads:1,cancelled:true});
});
test('honor exact byte limit across split UTF-8 characters',async()=>{
  const data={message:'تم'}, bytes=new TextEncoder().encode(JSON.stringify(data));
  const {state,response}=fragments(Array.from(bytes,b=>Uint8Array.of(b)));
  assert.deepEqual(await readSettledJson(response,paidTx,bytes.length),data);
  assert.equal(state.cancelled,false);
});
test('settled stalled read times out, cancels and preserves the no-retry message',async t=>{
  t.mock.timers.enable({apis:['setTimeout']});
  let cancelled=false;
  const response=new Response(new ReadableStream({cancel(){cancelled=true}}));
  const result=readSettledJson(response,paidTx);
  t.mock.timers.tick(15001);
  await assert.rejects(result,/Settlement already reported success.*timed out.*do not retry automatically/);
  assert.ok(cancelled);assert.equal(response.body.locked,false);
});
test('stream failures after settlement do not disclose underlying errors',async()=>{
  const response=new Response(new ReadableStream({pull(c){c.error(Error('internal detail'))}}));
  await assert.rejects(readSettledJson(response,paidTx),e=>
    !e.message.includes('internal detail')&&/could not be read.*do not retry automatically/.test(e.message));
});
test('unproductive response is cancelled even with no declared length',async()=>{
  const {response,state}=fragments(Array.from({length:100},()=>new Uint8Array(0)));
  await assert.rejects(readBoundedJson(response),/no progress/);
  assert.equal(state.cancelled,true);
});
test('SDK can consume a checked 402 body once with the original response drained',async()=>{
  const r=new Response(JSON.stringify(good),{status:402,headers:{'content-encoding':'gzip','content-length':'100'}});
  const replay=await checkedChallenge(r,ROUTES.email);
  assert.ok(r.bodyUsed);assert.equal(replay.status,402);
  assert.equal(replay.headers.get('content-encoding'),null);
  assert.equal(replay.headers.get('content-length'),null);
  assert.deepEqual(await replay.json(),good);
});
test('header-only payment challenge survives the SDK handoff',async()=>{
  const v=Buffer.from(JSON.stringify(good)).toString('base64');
  const r=new Response(null,{status:402,headers:{'payment-required':v}});
  const replay=await checkedChallenge(r,ROUTES.email);
  assert.equal(replay.headers.get('payment-required'),v);
  assert.equal(await replay.text(),'');
});
test('even a valid header cannot bypass the 402 body cap',async()=>{
  const v=Buffer.from(JSON.stringify(good)).toString('base64');
  const {response,state}=fragments([new Uint8Array(40001),new Uint8Array(1)],{status:402,headers:{'payment-required':v}});
  await assert.rejects(checkedChallenge(response,ROUTES.email),/exceeds 40000/);
  assert.deepEqual(state,{reads:1,cancelled:true});
});
test('resource guard still blocks cross-service challenges',async()=>{
  await assert.rejects(checkedChallenge(new Response(JSON.stringify(good),{status:402}),ROUTES.web),/resource URL mismatch/);
});


for (const field of ['payTo','asset','amount']) {
  test('rejects array instead of quote string: '+field,()=>{
    const x=clone(good);
    x.accepts[0][field]=[x.accepts[0][field]];
    assert.throws(()=>validateQuote(x,ROUTES.email),/mismatch|Invalid/);
  });
}
test('rejects numeric amount before handing a challenge to the SDK',async()=>{
  const x=clone(good);x.accepts[0].amount=1000;
  const response=new Response(JSON.stringify(good),{status:402,headers:{'payment-required':receipt(x)}});
  await assert.rejects(checkedChallenge(response,ROUTES.email),/Invalid atomic/);
});
test('rejects null payment option cleanly',()=>{
  assert.throws(()=>validateQuote({...good,accepts:[null]},ROUTES.email),/shape/);
});
test('rejects array-valued settlement hash even with the correct signer',()=>{
  assert.throws(()=>requirePaymentReceipt(receipt({...settled,transaction:[settled.transaction]}),settled.network,settled.payer),/transaction hash/);
});
test('rejects array-valued payer with or without an expected signer',()=>{
  for(const signer of [null,settled.payer]){
    assert.throws(()=>requirePaymentReceipt(receipt({...settled,payer:[settled.payer]}),settled.network,signer),/payer is invalid/);
  }
});
test('rejects array-valued expected signer',()=>{
  assert.throws(()=>requirePaymentReceipt(receipt(settled),settled.network,[settled.payer]),/does not match/);
});
test('rejects malformed optional settlement amounts and mismatched amounts',()=>{
  for (const amount of [1000,['1000'],'','0x3e8','999','1001']){
    assert.throws(()=>requirePaymentReceipt(receipt({...settled,amount}),settled.network,settled.payer,'1000'),/amount.*reconcile/i);
  }
});
test('accepts matching settlement amount or omission on the exact rail',()=>{
  for(const row of [settled,{...settled,amount:'1000'}]){
    assert.equal(requirePaymentReceipt(receipt(row),settled.network,settled.payer,'1000').transaction,settled.transaction);
  }
});
test('the POST challenge must match the initial price even below the cap',async()=>{
  const x=clone(good);x.accepts[0].amount='999';
  for (const [row,expected] of [[x,'1000'],[good,'999']]){
    await assert.rejects(checkedChallenge(new Response(JSON.stringify(row),{status:402}),ROUTES.email,expected),/amount changed/);
  }
  const same=await checkedChallenge(new Response(JSON.stringify(good),{status:402}),ROUTES.email,'1000');
  assert.deepEqual(await same.json(),good);
});

import { planWeb, selectionSchema, verifyPrice, runPlanner } from './plan-web.mjs';

const sources = [...'abcde'].map(id => ({ id, url: 'https://example.com/' + id }));
sources.push({id:'copy',url:sources[0].url});
const picks = {ids: ['a','b','a','c','d','e','copy']};
test('web plan: preserve citation order across repeats, aliases and batches', () => {
  const p = planWeb(picks, sources, 4000);
  assert.equal(p.status,'review_only');
  assert.equal(p.total_micro_usdc,4000);
  assert.equal(p.quote,'offline_assumption');
  assert.equal(p.payment_authorized,false);
  assert.deepEqual(p.batches.flatMap(b=>b.urls),sources.slice(0,5).map(s=>s.url));
  assert.ok(p.batches.every(b=>b.respect_robots && b.urls.length<=3));
  assert.deepEqual(p.citation_map.map(x=>x.id),picks.ids);
  for(const {id,batch,item} of p.citation_map)
    assert.equal(p.batches[batch].urls[item],sources.find(x=>x.id===id).url);
});
test('web plan: all group boundaries up to 120 inputs, cap off by one', () => {
  const rows = Array.from({length:120},(_,i)=>({id:String(i),url:'https://example.com/'+i}));
  for(let n=1;n<=120;n++){
    const selection = {ids:rows.slice(0,n).map(x=>x.id)};
    const cap = Math.ceil(n/3)*2000;
    const p = planWeb(selection,rows,cap);
    assert.equal(p.total_micro_usdc,cap);
    assert.equal(p.batches.length,Math.ceil(n/3));
    const blocked = planWeb(selection,rows,cap-1);
    assert.equal(blocked.status,'over_budget');
    assert.deepEqual(blocked.batches,[]);
    assert.deepEqual(blocked.citation_map,[]);
  }
});
test('web plan: cannot override policy with model parameters', () => {
  assert.equal(selectionSchema.additionalProperties,false);
  for(const x of [null,{},[],{ids:[]},{ids:['missing']},{ids:[1]},{ids:['a'],cap:40000},
    {ids:['a'],urls:['https://other.com/']},{ids:Array(121).fill('a')},{ids:['__proto__']}])
    assert.throws(()=>planWeb(x,sources,4000));
  for(const cap of ['4000',1.5,NaN,Infinity,-1,null,2**55]) assert.throws(()=>planWeb(picks,sources,cap));
  for(const c of [[...sources,sources[0]],[],null,[null],Array(121).fill(sources[0])])
    assert.throws(()=>planWeb(picks,c,4000));
});
test('web plan: reject ambiguous, sensitive and unsupported URL forms', () => {
  for(const url of ['http://site.org/','https://a.org/?secret=1','https://a.org/#jump',
    'https://a.org:443/','https://a.org/../b','https://name@a.org/','https://a.org/%2e',
    'https://127.0.0.1/','https://[::1]/','https://foo.local/','https://localhost/',
    'https://foo.lan/','https://a.org/'+'a'.repeat(1800),'https://a.org/\n',0])
    assert.throws(()=>planWeb({ids:['a']},[{id:'a',url}],2000));
});
function webOffer() {
  const q=clone(good);
  q.resource.url=good.resource.url.replace(ROUTES.email.slug, ROUTES.web.slug);
  q.accepts[0].amount='2000';
  const properties = {urls:{type:'array',minItems:1,maxItems:3},respect_robots:{type:'boolean'}};
  const input = {properties:{method:{const:'POST'},body:{properties}}};
  q.extensions={bazaar:{schema:{properties:{input}}}};
  return q;
}
test('web plan: reject a correct price with smaller batches or inconsistent body',async()=>{
  const offer=webOffer(), encoded=Buffer.from(JSON.stringify(offer)).toString('base64');
  offer.extensions.bazaar.schema.properties.input.properties.body.properties.urls.maxItems=1;
  for (const headers of [{},{'payment-required':encoded}])
    await assert.rejects(verifyPrice(async()=>Response.json(offer,{status:402,headers})),/batch contract/);
  await assert.rejects(verifyPrice(async()=>Response.json(good,{status:402,headers:{'payment-required':encoded}})));
});
test('web plan: fixed unsigned GET with no request data, rejects quote drift', async () => {
  let count=0;
  await verifyPrice(async (url,o)=>{
    count++;
    assert.equal(url,webOffer().resource.url);
    assert.equal(o.method,'GET');
    assert.equal(o.credentials,'omit');
    assert.equal(o.redirect,'error');
    assert.deepEqual(o.headers,{accept:'application/json'});
    assert.equal(o.body,undefined);
    return Response.json(webOffer(),{status:402});
  });
  assert.equal(count,1);
  for(const amount of ['2001','1999',2000]){
    const q=webOffer(); q.accepts[0].amount=amount;
    await assert.rejects(verifyPrice(async()=>Response.json(q,{status:402})));
  }
  await assert.rejects(verifyPrice(async()=>Response.json(good,{status:402})));
  await assert.rejects(verifyPrice(async()=>Response.json(webOffer(),{status:200})));
});
test('web plan: reject payment flags or ambiguous caps before I/O',async()=>{
  assert.deepEqual(await runPlanner(['--schema']),selectionSchema);
  for(const args of [['a','b','1','--pay'],['a','b','1e4'],['a','b','-1'],['a','b','0.1'],['a','b','001']])
    await assert.rejects(runPlanner(args),/Usage/);
});
