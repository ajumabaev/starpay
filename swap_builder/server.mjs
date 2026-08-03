/**
 * Builds STON.fi jetton→TON swap tx params via the official SDK.
 * Python signs/broadcasts with tonutils — this service only constructs messages.
 */
import http from "node:http";
import { Client, dexFactory } from "@ston-fi/sdk";

const PORT = Number(process.env.PORT || 8091);
const INTERNAL_SERVICE_TOKEN = process.env.INTERNAL_SERVICE_TOKEN || "";
const TONCENTER_API_KEY = process.env.TONCENTER_API_KEY || "";
const TONCENTER_ENDPOINT =
  process.env.TONCENTER_ENDPOINT || "https://toncenter.com/api/v2/jsonRPC";

function json(res, status, body) {
  const payload = JSON.stringify(body);
  res.writeHead(status, {
    "Content-Type": "application/json",
    "Content-Length": Buffer.byteLength(payload),
  });
  res.end(payload);
}

function requireInternal(req) {
  if (!INTERNAL_SERVICE_TOKEN) return true;
  return req.headers["x-internal-token"] === INTERNAL_SERVICE_TOKEN;
}

async function readJson(req) {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  if (!chunks.length) return {};
  return JSON.parse(Buffer.concat(chunks).toString("utf8"));
}

function cellToBase64(cell) {
  if (!cell) return "";
  if (typeof cell.toBoc === "function") {
    return Buffer.from(cell.toBoc()).toString("base64");
  }
  if (typeof cell.toString === "function") {
    // Some SDK versions return already-serialized bodies.
    return String(cell);
  }
  throw new Error("Unsupported body cell type");
}

function addressToString(addr) {
  if (!addr) return "";
  if (typeof addr === "string") return addr;
  if (typeof addr.toString === "function") {
    return addr.toString({ urlSafe: true, bounceable: true });
  }
  return String(addr);
}

/** STON REST returns snake_case; @ston-fi/sdk dexFactory expects camelCase. */
function normalizeRouter(router) {
  if (!router || typeof router !== "object") return router;
  return {
    ...router,
    address: router.address,
    majorVersion: router.majorVersion ?? router.major_version,
    minorVersion: router.minorVersion ?? router.minor_version,
    ptonMasterAddress: router.ptonMasterAddress ?? router.pton_master_address,
    ptonWalletAddress: router.ptonWalletAddress ?? router.pton_wallet_address,
    ptonVersion: router.ptonVersion ?? router.pton_version,
    routerType: router.routerType ?? router.router_type,
    poolCreationEnabled: router.poolCreationEnabled ?? router.pool_creation_enabled,
  };
}

async function buildJettonToTon(payload) {
  const simulation = payload.simulation;
  const userWalletAddress = String(payload.user_wallet_address || "").trim();
  const queryId = payload.query_id != null ? BigInt(payload.query_id) : BigInt(Date.now());

  if (!simulation || typeof simulation !== "object") {
    throw new Error("simulation is required");
  }
  if (!userWalletAddress) {
    throw new Error("user_wallet_address is required");
  }
  const routerInfo = normalizeRouter(simulation.router);
  if (!routerInfo || !routerInfo.address) {
    throw new Error("simulation.router.address is required");
  }
  if (routerInfo.majorVersion == null || routerInfo.minorVersion == null) {
    throw new Error("simulation.router major/minor version missing");
  }

  const tonClient = new Client({
    endpoint: TONCENTER_ENDPOINT,
    apiKey: TONCENTER_API_KEY || undefined,
  });
  const dexContracts = dexFactory(routerInfo);
  const router = tonClient.open(dexContracts.Router.create(routerInfo.address));
  const ptonAddress = routerInfo.ptonMasterAddress;
  if (!ptonAddress) {
    throw new Error("simulation.router.pton_master_address is required");
  }
  const proxyTon = dexContracts.pTON.create(ptonAddress);

  const txParams = await router.getSwapJettonToTonTxParams({
    userWalletAddress,
    offerJettonAddress: simulation.offer_address || simulation.offerAddress,
    offerAmount: simulation.offer_units || simulation.offerUnits,
    minAskAmount:
      simulation.min_ask_units ||
      simulation.minAskUnits ||
      simulation.recommended_min_ask_units,
    proxyTon,
    queryId,
  });

  const value =
    typeof txParams.value === "bigint"
      ? txParams.value.toString()
      : String(txParams.value ?? txParams.gasAmount ?? "0");

  return {
    to: addressToString(txParams.to || txParams.address),
    value,
    body_b64: cellToBase64(txParams.body),
    query_id: queryId.toString(),
  };
}

const server = http.createServer(async (req, res) => {
  try {
    if (req.method === "GET" && req.url === "/health") {
      return json(res, 200, { ok: true });
    }
    if (req.method === "POST" && req.url === "/v1/build-jetton-to-ton") {
      if (!requireInternal(req)) {
        return json(res, 401, { ok: false, error: "unauthorized" });
      }
      const body = await readJson(req);
      const result = await buildJettonToTon(body);
      return json(res, 200, { ok: true, ...result });
    }
    return json(res, 404, { ok: false, error: "not_found" });
  } catch (err) {
    console.error("swap_builder_error", err);
    return json(res, 500, {
      ok: false,
      error: err instanceof Error ? err.message : String(err),
    });
  }
});

server.listen(PORT, "0.0.0.0", () => {
  console.log(`swap_builder listening on :${PORT}`);
});
