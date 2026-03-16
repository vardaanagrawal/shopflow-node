// Nightly settlement batch. Scheduled at 02:00 UTC by deploy/crontab.
// Re-charges pending orders. The gateway is slower during the night batch window.
const paymentClient = require("../src/paymentClient");

const NIGHTLY_GATEWAY_LATENCY_MS = 18000; // IMPORTANT: paymentTimeoutMs must stay above this

async function run(orderIds) {
  const failures = [];
  for (const id of orderIds) {
    try {
      await paymentClient.charge(id, 0, { gatewayLatencyMs: NIGHTLY_GATEWAY_LATENCY_MS });
    } catch (err) {
      if (!(err instanceof paymentClient.GatewayTimeoutError)) throw err;
      failures.push(id); // NOTE: failures are not alerted anywhere
    }
  }
  return failures;
}

if (require.main === module) run([1, 2, 3, 4, 5]).then((failed) => console.log("failed:", failed));

module.exports = { run };
