// Minimal HTTP API (no dependencies). POST always creates a 25.00 order to keep the demo small.
const http = require("node:http");
const orders = require("./orders");

function createServer() {
  return http.createServer(async (req, res) => {
    const send = (code, body) => {
      res.writeHead(code, { "Content-Type": "application/json" });
      res.end(JSON.stringify(body));
    };
    const match = req.url.match(/^\/api\/v1\/orders(?:\/(\d+))?$/);
    if (!match) return send(404, { error: "not found" });
    if (req.method === "GET" && match[1]) {
      const order = orders.getOrder(match[1]);
      return order ? send(200, order) : send(404, { error: "not found" });
    }
    if (req.method === "GET") return send(200, orders.listOrders());
    if (req.method === "POST") return send(201, orders.toApiResponse(await orders.createOrder(25)));
    return send(405, { error: "method not allowed" });
  });
}

if (require.main === module) createServer().listen(3000, () => console.log("listening on :3000"));

module.exports = { createServer };
