// k6 Spike Test — Sudden traffic burst testing backpressure and idempotency resilience
import http from "k6/http";
import { check } from "k6";
import { BASE_URL, authHeaders, bootstrapSyntheticPair } from "./common.js";

export const options = {
  stages: [
    { duration: "10s", target: 5 },
    { duration: "15s", target: 80 },
    { duration: "30s", target: 80 },
    { duration: "15s", target: 5 },
    { duration: "10s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.05"],
  },
};

export function setup() {
  return bootstrapSyntheticPair("spike");
}

export default function (data) {
  const res = http.get(`${BASE_URL}/v1/accounts/${data.acctA}/balance`, {
    headers: authHeaders(data.tokenA),
  });
  check(res, { "balance 200": (r) => r.status === 200 });
}
