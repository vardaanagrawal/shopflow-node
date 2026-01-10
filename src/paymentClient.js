// Talks to the (simulated) payment gateway.
const config = require("./config");

class GatewayTimeoutError extends Error {}

// `gatewayLatencyMs` simulates how long the gateway takes to answer.
async function charge(orderId, amount, { gatewayLatencyMs = 1000 } = {}) {
  const timeout = config.get("paymentTimeoutMs");
  if (gatewayLatencyMs > timeout) {
    throw new GatewayTimeoutError(`order ${orderId}: gateway took ${gatewayLatencyMs}ms, limit ${timeout}ms`);
  }
  return { orderId, status: "charged" };
}

module.exports = { charge, GatewayTimeoutError };
