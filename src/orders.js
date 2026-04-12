// Order creation and listing (used by the web API).
const paymentClient = require("./paymentClient");
const config = require("./config");

const store = new Map(); // stands in for the real database
let nextId = 1;

function reset() {
  store.clear();
  nextId = 1;
}

async function createOrder(amount) {
  const order = { id: nextId++, amount, currency: "USD", status: "NEW" };
  store.set(order.id, order);
  await paymentClient.charge(order.id, amount);
  order.status = "PAID";
  return order;
}

// The public API shape. Other systems depend on it.
function toApiResponse(order) {
  return { id: order.id, amount: order.amount.toFixed(2), currency: order.currency, status: order.status };
}

function listOrders() {
  const limit = config.get("orderPageSize");
  return [...store.values()].toSorted((a, b) => b.amount - a.amount).slice(0, limit).map(toApiResponse);
}

function getOrder(id) {
  const order = store.get(Number(id));
  return order ? toApiResponse(order) : null;
}

module.exports = { createOrder, listOrders, getOrder, toApiResponse, reset };
