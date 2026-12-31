/**
 * DOHMAN x402 buyer quickstart — explicit spend opt-in, known seller, fail closed.
 * \`node buyer.mjs --quote email\` makes no payment.
 * \`node buyer.mjs --pay email\` MAY TRANSFER REAL USDC after quote validation.
 */
const BASE = 'https://tutevpsjeewjulryvvdo.supabase.co/functions/v1/';
const RECIPIENT = '0xcfFC976906D38aA752937C9785Ed4f3FD046a946'.toLowerCase();
const USDC = '0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913'.toLowerCase();
const CHAIN = 'eip155:8453';
const MAX_PRICE_MICRO_USDC = 5000n;
export const ROUTES = Object.freeze({
  email: Object.freeze({slug:'x402-email-verify-evidence',max:1000n,body:{email:'support@example.com'}}),
  domain: Object.freeze({slug:'x402-domain-company-enrich',max:3000n,body:{domain:'example.com'}}),
  batch: Object.freeze({slug:'x402-email-verify-batch',max:5000n,body:{emails:['support@example.com','sales@example.com']}}),
  web: Object.freeze({slug:'x402-safe-web-read',max:2000n,body:{urls:['https://example.com/'],respect_robots:true}}),
});
export function quoteFromHeadersOrBody(headerValue, data) {
  let challenge = data;
  if (headerValue) {
    if(typeof headerValue!=='string'||headerValue.length>40000)throw Error('Payment header exceeds limits');
    try {challenge=JSON.parse(Buffer.from(headerValue.replaceAll('-','+').replaceAll('_','/'),'base64').toString('utf8'))}
    catch {throw Error('Malformed PAYMENT-REQUIRED header')}
  }
  if(!challenge||challenge.x402Version!==2||!Array.isArray(challenge.accepts)) throw Error('Expected x402 v2 Payment Required quote');
  return challenge;
}
export function validateQuote(quote, route, opts={}) {
  if (!route?.max || !quote || quote.x402Version!==2 || !Array.isArray(quote.accepts) || quote.accepts.length!==1) throw Error('Unexpected payment quote shape');
  if(!quote.resource||quote.resource.url!==BASE+route.slug)throw Error('Payment resource URL mismatch');
  const a=quote.accepts[0];
  if(!a||typeof a!=='object'||Array.isArray(a))throw Error('Unexpected payment quote shape');
  if(a.scheme!=='exact'||a.network!==CHAIN||
     typeof a.asset!=='string'||a.asset.toLowerCase()!==USDC||
     typeof a.payTo!=='string'||a.payTo.toLowerCase()!==RECIPIENT) throw Error('Payment recipient or settlement rail mismatch');
  if(typeof a.amount!=='string'||!/^\d{1,9}$/.test(a.amount)) throw Error('Invalid atomic payment amount');
  const atomic=BigInt(a.amount),cap=opts.maxAtomic??MAX_PRICE_MICRO_USDC;
  if (atomic<=0n||atomic>cap||atomic>route.max) throw Error('Payment quote exceeds strict maximum');
  return {usd:Number(atomic)/1_000_000,atomic:String(atomic),network:CHAIN,payTo:RECIPIENT,service:route.slug};
}
export function permittedService(raw) {
  if(typeof raw!=='string'||!Object.prototype.hasOwnProperty.call(ROUTES,raw))throw Error('Unknown service; choose email, domain, batch or web');
  return ROUTES[raw];
}
export function requirePaymentReceipt(headerValue,expectedNetwork=CHAIN,expectedPayer=null,expectedAtomic=null) {
  if(typeof headerValue!=='string'||headerValue.length===0)throw Error('Paid execution missing payment-response receipt; reconcile wallet before retrying');
  if(headerValue.length>40000)throw Error('Payment response receipt exceeds limits');
  let receipt;
  try {receipt=JSON.parse(Buffer.from(headerValue.replaceAll('-','+').replaceAll('_','/'),'base64').toString('utf8'))}
  catch {throw Error('Malformed payment-response receipt')}
  if(!receipt||receipt.success!==true)throw Error('Payment settlement did not report success; reconcile wallet before retrying');
  if(receipt.network!==expectedNetwork)throw Error('Payment receipt network mismatch');
  if(typeof receipt.transaction!=='string'||!/^0x[0-9a-fA-F]{64}$/.test(receipt.transaction))throw Error('Payment receipt transaction hash is invalid');
  if(typeof receipt.payer!=='string'||!/^0x[0-9a-fA-F]{40}$/.test(receipt.payer))throw Error('Payment receipt payer is invalid');
  if(expectedPayer!==null&&(typeof expectedPayer!=='string'||!/^0x[0-9a-fA-F]{40}$/.test(expectedPayer)||receipt.payer.toLowerCase()!==expectedPayer.toLowerCase()))throw Error('Payment receipt payer does not match signing wallet');
  // In v2 the amount may be absent. If supplied, never coerce it or
  // report an execution for a different price on this exact-price rail.
  if(Object.hasOwn(receipt,'amount')&&(
    typeof receipt.amount!=='string'||!/^\d{1,9}$/.test(receipt.amount)||BigInt(receipt.amount)===0n||
    (expectedAtomic!==null&&String(BigInt(receipt.amount))!==expectedAtomic)
  ))throw Error('Settlement amount invalid or different from quote in '+receipt.transaction+'; reconcile wallet before retrying');
  return Object.freeze({success:true,transaction:receipt.transaction,network:receipt.network,payer:receipt.payer});
}
// Bound decoded bytes as they arrive, even without Content-Length. Never
// await a remote stream's cancellation: it may itself fail to finish.
async function readBytes(response,maxBytes,label,timeoutMs=15000) {
  const body=response?.body;
  if(!body||typeof body.getReader!=='function'||body.locked)throw Error(label+' is unavailable');
  if(!Number.isSafeInteger(maxBytes)||maxBytes<=0||maxBytes>1_000_000)throw Error('Invalid response limit');
  const declared=response.headers?.get?.('content-length');
  const reader=body.getReader();
  let done=false,timer;
  try{
    if(declared!=null&&/^\d+$/.test(declared)&&Number(declared)>maxBytes)throw Error(label+' exceeds '+maxBytes+' bytes');
    const result=new Uint8Array(maxBytes);
    // Race the entire read, not every chunk, so a fragmented response
    // does not accumulate one pending timer reaction per chunk.
    const consume=async()=>{
      let used=0,empty=0;
      while(true){
        let part;
        try{part=await reader.read()}catch{throw Error(label+' could not be read')}
        if(part.done){done=true;return result.subarray(0,used)}
        if(!(part.value instanceof Uint8Array))throw Error(label+' could not be read');
        if(part.value.byteLength>maxBytes-used)throw Error(label+' exceeds '+maxBytes+' bytes');
        empty=part.value.byteLength===0?empty+1:0;
        if(empty>64)throw Error(label+' stream made no progress');
        result.set(part.value,used);
        used+=part.value.byteLength;
      }
    };
    const deadline=new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error(label+' timed out')),timeoutMs)});
    return await Promise.race([consume(),deadline]);
  }finally{
    clearTimeout(timer);
    if(!done)void reader.cancel().catch(()=>{});
    reader.releaseLock();
  }
}
function parseBytes(bytes,label) {
  let text;
  try {text=new TextDecoder('utf-8',{fatal:true}).decode(bytes)} catch {throw Error(label+' is not valid UTF-8')}
  try {return JSON.parse(text)} catch {throw Error(label+' is not valid JSON')}
}
export async function readBoundedJson(response,maxBytes=40000,label='JSON body') {
  return parseBytes(await readBytes(response,maxBytes,label),label);
}
export async function readSettledJson(response,transaction,maxBytes=1_000_000) {
  try{return await readBoundedJson(response,maxBytes,'paid response')}
  catch(e){throw Error('Settlement already reported success in '+transaction+'; '+e.message+'; do not retry automatically')}
}
// Validate once and give the SDK just the checked bytes, never an unbounded clone.
async function readChallenge(response,route) {
  if(response.status!==402)throw Error('Expected HTTP 402');
  const header=response.headers.get('payment-required');
  const bytes=response.body===null?null:await readBytes(response,40000,'Payment quote',9000);
  const terms=validateQuote(quoteFromHeadersOrBody(header,header||!bytes?null:parseBytes(bytes,'Payment quote')),route);
  return {bytes,terms};
}
export async function checkedChallenge(response,route,expectedAtomic=null) {
  const {bytes,terms}=await readChallenge(response,route);
  if(expectedAtomic!==null&&terms.atomic!==expectedAtomic)throw Error('Payment amount changed since initial quote; stop and review before retrying');
  const headers=new Headers(response.headers);
  for(const name of ['content-length','content-encoding','transfer-encoding'])headers.delete(name);
  return new Response(bytes,{status:402,headers});
}
async function readQuote(url,route) {
  const ctrl=new AbortController();const t=setTimeout(()=>ctrl.abort(),9000);
  try {
    const res=await fetch(url,{method:'GET',redirect:'manual',signal:ctrl.signal,headers:{accept:'application/json'}});
    if(res.status!==402)throw Error('Expected unpaid HTTP 402, got '+res.status);
    return (await readChallenge(res,route)).terms;
  } finally {clearTimeout(t)}
}
export async function main(argv=process.argv.slice(2)) {
  const pay=argv[0]==='--pay',quote=argv[0]==='--quote';
  if(!pay&&!quote)throw Error('Usage: node buyer.mjs --quote email | --pay email');
  const route=permittedService(argv[1]),url=BASE+route.slug;
  const terms=await readQuote(url,route);
  console.log(JSON.stringify({status:'quote_validated',service:route.slug,price_usdc:terms.usd,network:terms.network,recipient:terms.payTo,will_pay:pay},null,2));
  if(!pay){console.log('NO FUNDS SPENT. To pay, install @x402/fetch @x402/evm viem, set EVM_PRIVATE_KEY locally, and use --pay explicitly.');return 0;}
  const key=process.env.EVM_PRIVATE_KEY;
  if(typeof key!=='string'||!/^0x[0-9a-fA-F]{64}$/.test(key))throw Error('EVM_PRIVATE_KEY missing or malformed; do not paste it into a webpage');
  const [{x402Client,wrapFetchWithPayment},{registerExactEvmScheme},{privateKeyToAccount}]=await Promise.all([import('@x402/fetch'),import('@x402/evm/exact/client'),import('viem/accounts')]);
  const client=new x402Client(),account=privateKeyToAccount(key);
  registerExactEvmScheme(client,{signer:account});
  const guarded=async(urlOrRequest,init)=>{
    const actual=typeof urlOrRequest==='string'?urlOrRequest:urlOrRequest?.url;
    if(actual!==url)throw Error('Refusing request to unexpected endpoint');
    const result=await fetch(urlOrRequest,{...init,redirect:'manual'});
    if(result.status===402){
      return checkedChallenge(result,route,terms.atomic);
    } else if(result.status>=300&&result.status<400)throw Error('Refusing redirect');
    return result;
  };
  const paidFetch=wrapFetchWithPayment(guarded,client);
  const response=await paidFetch(url,{method:'POST',headers:{'content-type':'application/json','accept':'application/json'},body:JSON.stringify(route.body),redirect:'manual'});
  if(!response.ok)throw Error('Paid execution returned HTTP '+response.status+'; check wallet before retrying.');
  const receipt=requirePaymentReceipt(response.headers.get('payment-response'),CHAIN,account.address,terms.atomic);
  const data=await readSettledJson(response,receipt.transaction);
  console.log(JSON.stringify({status:'executed',response:data,payment_receipt:{transaction:receipt.transaction,network:receipt.network}},null,2));
  return 0;
}
if(process.argv[1]&&import.meta.url===new URL('file://'+process.argv[1]).href){main().catch(err=>{console.error('ERROR:',err.message);process.exitCode=1;});}

