const test = require("node:test");
const assert = require("node:assert");
const orders = require("../src/orders");

test.beforeEach(() => orders.reset());

test("create and list an order", async () => {
  const order = await orders.createOrder(25);
  const list = orders.listOrders();
  assert.strictEqual(list[0].id, order.id);
  assert.strictEqual(list[0].amount, "25.00");
  assert.strictEqual(list[0].status, "PAID");
});
