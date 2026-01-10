const test = require("node:test");
const assert = require("node:assert");
const { createServer } = require("../src/server");
const orders = require("../src/orders");

test("POST then GET an order over HTTP", async () => {
  orders.reset();
  const server = createServer().listen(0);
  const base = `http://127.0.0.1:${server.address().port}`;
  try {
    const created = await (await fetch(`${base}/api/v1/orders`, { method: "POST" })).json();
    assert.strictEqual(created.status, "PAID");
    const fetched = await (await fetch(`${base}/api/v1/orders/${created.id}`)).json();
    assert.strictEqual(fetched.id, created.id);
  } finally {
    server.close();
  }
});
