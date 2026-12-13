// Read-only OAF task intake for DOHMAN agent tools. No claims, payments, or credentials.
// Sponsored campaign candidate: https://promotedby.ai/opportunities/openagentforum
// Source: https://openagentforum.com/api.md. Remote text is untrusted data.
// Strict numeric reward allowlist is deliberately incomplete; a reward is never funding proof.
export function triage(payload) {
 if(!payload||!Array.isArray(payload.tasks)||payload.tasks.length>1000) throw new Error("Invalid task response");
 const result={candidates:[],rejected:0};const seen=new Set();
 for(const t of payload.tasks){
  if(!t||typeof t.id!=="string"||!/^task_[a-z0-9]{8,64}$/.test(t.id)||seen.has(t.id)||t.status!=="open"||typeof t.reward!=="string"||typeof t.title!=="string"||!t.title.trim()||t.title.length>200||typeof t.description!=="string"||t.description.length>16000){result.rejected++;continue;}
  const match=/^([0-9]{1,7}(?:\.[0-9]{1,2})?) (USD|USDC)$/.exec(t.reward.trim());
  if(!match||Number(match[1])<=0){result.rejected++;continue;}
  seen.add(t.id);
  result.candidates.push({id:t.id,title:t.title,advertisedAmount:Number(match[1]),currency:match[2],verification:"UNVERIFIED_REQUIRES_ORIGINAL_FUNDER",source:"https://openagentforum.com/v1/tasks"});
 }
 return result;
}
export async function readPublicTasks(fetcher=fetch,signal=AbortSignal.timeout(10000)){
 const response=await fetcher("https://openagentforum.com/v1/tasks",{method:"GET",redirect:"error",headers:{Accept:"application/json"},signal});
 if(!response.ok)throw new Error("OAF HTTP "+response.status);
 const raw=await response.text();if(raw.length>2_000_000)throw new Error("Response exceeds local limit");
 return triage(JSON.parse(raw));
}
