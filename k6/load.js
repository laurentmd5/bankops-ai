// k6 Load Test — Nominal sustained traffic validating SLO (P95 < 300ms, error < 1%)
import http from "k6/http";
import { check, sleep } from "k6";
import { BASE_URL, authHeaders, bootstrapSyntheticPair } from "./common.js";

export const options = {
  stages: [
    { duration: "30s", target: 10 },
    { duration: "2m", target: 20 },
    { duration: "30s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<300", "p(99)<600"],
  },
};

export function setup() {
  return bootstrapSyntheticPair("load");
}

export default function (data) {
  const key = `load-${__VU}-${__ITER}-${Date.now()}`;
  const res = http.post(
    `${BASE_URL}/v1/transfers`,
    JSON.stringify({
      source_account_id: data.acctA,
      destination_account_id: data.acctB,
      amount: "0.10",
      currency: "EUR",
      reference: "k6 load",
    }),
    { headers: authHeaders(data.tokenA, key) }
  );
  check(res, { "transfer 201": (r) => r.status === 201 });
  sleep(0.2);
}
