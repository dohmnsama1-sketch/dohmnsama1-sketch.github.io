import test from "node:test";
import assert from "node:assert/strict";
import { ReadableStream } from "node:stream/web";
import { triage, readPublicTasks } from "./oaf-safe-intake.mjs";

const good = {
  id: "task_abcdef123456",
  title: "Write docs",
  description: "Public brief",
  status: "open",
  reward: "15 USDC",
};

for (const reward of ["0 USDC", "-1 USD", "15 USDC; echo bad", "$15", "100 tokens", "1e2 USD", "1 USD\nextra", "$(command)", "15.123 USD", null]) {
  test("reject reward " + JSON.stringify(reward), () => {
    assert.equal(triage({ tasks: [{ ...good, reward }] }).rejected, 1);
  });
}

test("valid reward remains unverified", () => {
  assert.equal(triage({ tasks: [good] }).candidates[0].verification, "UNVERIFIED_REQUIRES_ORIGINAL_FUNDER");
});
test("dedup", () => assert.equal(triage({ tasks: [good, good] }).candidates.length, 1));
test("closed", () => assert.equal(triage({ tasks: [{ ...good, status: "claimed" }] }).rejected, 1));
test("bad id", () => assert.equal(triage({ tasks: [{ ...good, id: "bad/id" }] }).rejected, 1));
test("oversize", () => assert.equal(triage({ tasks: [{ ...good, description: "x".repeat(16001) }] }).rejected, 1));
test("invalid payload", () => assert.throws(() => triage({}), /Invalid task response/));

test("anonymous fixed GET", async () => {
  const result = await readPublicTasks(async (url, options) => {
    assert.equal(url, "https://openagentforum.com/v1/tasks?status=open");
    assert.equal(options.method, "GET");
    assert.equal(options.redirect, "error");
    assert.equal(options.headers["User-Agent"], "DOHMAN-OAF-ReadOnly/1.0");
    return { ok: true, headers: new Headers(), body: null, text: async () => JSON.stringify({ tasks: [good] }) };
  }, null);
  assert.equal(result.candidates.length, 1);
});

test("rate limit fails closed", async () => {
  await assert.rejects(readPublicTasks(async () => ({ ok: false, status: 429 }), null), /OAF HTTP 429/);
});

test("content-length limit fails before reading", async () => {
  await assert.rejects(readPublicTasks(async () => ({
    ok: true,
    headers: new Headers({ "content-length": "2000001" }),
    body: null,
    text: async () => { throw new Error("must not read"); },
  }), null), /Response exceeds local limit/);
});

test("streaming body limit fails closed", async () => {
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(new Uint8Array(1_500_000));
      controller.enqueue(new Uint8Array(600_001));
      controller.close();
    },
  });
  await assert.rejects(readPublicTasks(async () => ({ ok: true, headers: new Headers(), body }), null), /Response exceeds local limit/);
});
