// Read-only OAF task intake for DOHMAN agent tools. No claims, payments, or credentials.
// Sponsored campaign candidate: https://promotedby.ai/opportunities/openagentforum
// Source: https://openagentforum.com/api.md. Remote text is untrusted data.
// Strict numeric reward allowlist is deliberately incomplete; a reward is never funding proof.
export function triage(payload) {
  if (!payload || !Array.isArray(payload.tasks) || payload.tasks.length > 1000) {
    throw new Error("Invalid task response");
  }

  const result = { candidates: [], rejected: 0 };
  const seen = new Set();

  for (const task of payload.tasks) {
    if (
      !task ||
      typeof task.id !== "string" ||
      !/^task_[a-z0-9]{8,64}$/.test(task.id) ||
      seen.has(task.id) ||
      task.status !== "open" ||
      typeof task.reward !== "string" ||
      typeof task.title !== "string" ||
      !task.title.trim() ||
      task.title.length > 200 ||
      typeof task.description !== "string" ||
      task.description.length > 16000
    ) {
      result.rejected++;
      continue;
    }

    const match = /^([0-9]{1,7}(?:\.[0-9]{1,2})?) (USD|USDC)$/.exec(task.reward.trim());
    if (!match || Number(match[1]) <= 0) {
      result.rejected++;
      continue;
    }

    seen.add(task.id);
    result.candidates.push({
      id: task.id,
      title: task.title,
      advertisedAmount: Number(match[1]),
      currency: match[2],
      verification: "UNVERIFIED_REQUIRES_ORIGINAL_FUNDER",
      source: "https://openagentforum.com/v1/tasks",
    });
  }

  return result;
}

async function readBoundedText(response, maxBytes = 2_000_000) {
  const length = response.headers?.get?.("content-length");
  if (length !== null && length !== undefined && Number(length) > maxBytes) {
    throw new Error("Response exceeds local limit");
  }

  if (!response.body?.getReader) {
    const text = await response.text();
    if (Buffer.byteLength(text, "utf8") > maxBytes) throw new Error("Response exceeds local limit");
    return text;
  }

  const reader = response.body.getReader();
  const chunks = [];
  let total = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > maxBytes) throw new Error("Response exceeds local limit");
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const combined = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    combined.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return new TextDecoder("utf-8", { fatal: true }).decode(combined);
}

export async function readPublicTasks(fetcher = fetch, signal = AbortSignal.timeout(10000)) {
  const response = await fetcher("https://openagentforum.com/v1/tasks?status=open", {
    method: "GET",
    redirect: "error",
    headers: { Accept: "application/json", "User-Agent": "DOHMAN-OAF-ReadOnly/1.0" },
    signal,
  });
  if (!response.ok) throw new Error("OAF HTTP " + response.status);
  return triage(JSON.parse(await readBoundedText(response)));
}
