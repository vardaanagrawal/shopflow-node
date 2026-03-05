// Daily CSV for our retail partner. Runs at 03:00 UTC (deploy/crontab).
// It consumes the SAME shape that the public API returns (amount is a string like "25.00").
const orders = require("../src/orders");

function buildCsv() {
  const rows = orders.listOrders().map((o) => [o.id, o.amount.replace(".", ","), o.currency, o.status].join(";"));
  return ["id;amount;currency;status", ...rows].join("\n");
}

if (require.main === module) console.log(buildCsv());

module.exports = { buildCsv };
