// Loads config/default.json; the PAYMENT_TIMEOUT_MS environment variable can override it.
const fs = require("node:fs");
const path = require("node:path");

const FILE = path.join(__dirname, "..", "config", "default.json");

function load() {
  const cfg = JSON.parse(fs.readFileSync(FILE, "utf8"));
  if (process.env.PAYMENT_TIMEOUT_MS) cfg.paymentTimeoutMs = Number(process.env.PAYMENT_TIMEOUT_MS);
  return cfg;
}

module.exports = { load, get: (key) => load()[key] };
