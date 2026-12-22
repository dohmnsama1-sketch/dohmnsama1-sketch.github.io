import assert from 'node:assert/strict';import fs from 'node:fs';import {tokens,validateCatalog,isSafeGumroadUrl,buyerUrl,rankProducts} from './app.mjs';
const data=JSON.parse(fs.readFileSync(new URL('./catalog.json',import.meta.url),'utf8'));
const products=validateCatalog(data);let n=0;const check=(label,fn)=>{fn();console.log('PASS',label);n++};
check('eight quality-cleared published products',()=>assert.equal(products.length,8));
check('rights-review hold excluded from discovery',()=>assert.equal(products.some(p=>p.id==='healthcare-ai-article'),false));
check('unique product ids',()=>assert.equal(new Set(products.map(p=>p.id)).size,products.length));
check('real https gumroad paths',()=>assert.ok(products.every(p=>isSafeGumroadUrl(p.checkout_url))));
check('reject lookalike gumroad phishing domains',()=>assert.equal(isSafeGumroadUrl('https://gumroad.com.evil.com/l/test'),false));
check('reject http checkout',()=>assert.equal(isSafeGumroadUrl('http://gumroad.com/l/test'),false));
check('reject JS URL',()=>assert.equal(isSafeGumroadUrl('javascript:alert(1)'),false));
check('UTM applied to exact seller URL',()=>{const u=new URL(buyerUrl(products[0].checkout_url));assert.equal(u.searchParams.get('utm_source'),'dohm_agent_catalog');assert.equal(u.host,'dohmnsama.gumroad.com')});
check('one product matches source-monitoring',()=>assert.equal(rankProducts(products,'monitor source https agent')[0].id,'agent-source-health'));
check('client onboarding matching',()=>assert.equal(rankProducts(products,'client onboarding email')[0].id,'client-onboarding'));
check('Arabic captions matching',()=>assert.equal(rankProducts(products,'arabic captions')[0].id,'caption-templates'));
check('LLM prompts matching',()=>assert.equal(rankProducts(products,'llm prompts')[0].id,'prompt-vault'));
check('VAT does not invent a product',()=>assert.equal(rankProducts(products,'VAT return filings').length,0));
check('unknown query has no fabricated matches',()=>assert.equal(rankProducts(products,'quantum pineapple unicycle superconductor').length,0));
check('held healthcare category absent',()=>assert.equal(rankProducts(products,'','healthcare').length,0));
check('all quality-cleared products visible on empty search',()=>assert.equal(rankProducts(products,'').length,8));
check('different currencies retained',()=>assert.ok(products.some(p=>p.currency==='EUR')&&products.some(p=>p.currency==='USD')));
check('no paid API or fake A2A dependency',()=>{const src=fs.readFileSync(new URL('./app.mjs',import.meta.url),'utf8');assert.ok(!/localStorage|document\.cookie|payment_intent|fetch\(['"]https:\/\//.test(src))});
check('site includes mobility',()=>{const s=fs.readFileSync(new URL('./index.html',import.meta.url),'utf8');assert.ok(/@media\(max-width/.test(s)&&/aria-live/.test(s)&&!/value=\"healthcare\"/.test(s))});
for (const q of ['كابشن عربي','قوالب منشورات إنستغرام','كابشنات انستقرام',
                 'قوالب منشورات عربية','قَوَالِب المَنْشُورَات','الكـابشن','نصوص المنشورات']) {
  check('Arabic search: '+q,()=>{
    const matches=rankProducts(products,q);
    assert.deepEqual(matches.map(p=>p.id),['caption-templates']);
    const p=matches[0], link=new URL(buyerUrl(p.checkout_url));
    assert.deepEqual([p.amount,p.currency,link.origin+link.pathname],
      [5,'EUR','https://dohmnsama.gumroad.com/l/cihou']);
  });
}
check('Arabic search respects category',()=>assert.deepEqual(rankProducts(products,'كابشن','developer'),[]));
check('no generic or unrelated Arabic intent match',()=>{
  for (const q of ['قوالب ضريبة القيمة المضافة','عربي','إدارة حساب إنستغرام','جدولة منشورات انستغرام','مقاطع انستغرام'])
    assert.deepEqual(rankProducts(products,q),[],q);
});
console.log(`${n} deterministic tests passed`);
