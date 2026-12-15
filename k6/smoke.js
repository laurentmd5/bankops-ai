// k6 Smoke Test — Post-deployment / local sanity check
import http from "k6/http";
import { check, sleep } from "k6";
import { BASE_URL, authHeaders, bootstrapSyntheticPair } from "./common.js";

export const options = {
  vus: 1,
  iterations: 3,
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<300"],
  },
};

export function setup() {
  return bootstrapSyntheticPair("smoke");
}

export default function (data) {
  const live = http.get(`${BASE_URL}/health/live`);
  check(live, { "liveness 200": (r) => r.status === 200 });

  const key = `smoke-${__VU}-${__ITER}-${Date.now()}`;
  const trf = http.post(
    `${BASE_URL}/v1/transfers`,
    JSON.stringify({
      source_account_id: data.acctA,
      destination_account_id: data.acctB,
      amount: "1.00",
      currency: "EUR",
      reference: "k6 smoke",
    }),
    { headers: authHeaders(data.tokenA, key) }
  );
  check(trf, { "transfer posted 201": (r) => r.status === 201 });

  const bal = http.get(`${BASE_URL}/v1/accounts/${data.acctA}/balance`, {
    headers: authHeaders(data.tokenA),
  });
  check(bal, {
    "balance 200": (r) => r.status === 200,
    "strong consistency": (r) => r.json("consistency") === "strong",
  });
  sleep(0.5);
}
