const test = require("node:test");
const assert = require("node:assert");
const paymentClient = require("../src/paymentClient");

test("charge succeeds for normal latency", async () => {
  const result = await paymentClient.charge("o1", 10);
  assert.strictEqual(result.status, "charged");
});

test("charge times out when the gateway is very slow", async () => {
  await assert.rejects(
    () => paymentClient.charge("o2", 10, { gatewayLatencyMs: 999999 }),
    paymentClient.GatewayTimeoutError
  );
});
