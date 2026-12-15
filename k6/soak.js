// k6 Soak Test — Extended duration run to detect memory leaks, pool exhaustion, or lag drift
import http from "k6/http";
import { check, sleep } from "k6";
import { BASE_URL, authHeaders, bootstrapSyntheticPair } from "./common.js";

export const options = {
  stages: [
    { duration: "1m", target: 10 },
    { duration: "15m", target: 10 },
    { duration: "1m", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<300"],
  },
};

export function setup() {
  return bootstrapSyntheticPair("soak");
}

export default function (data) {
  const key = `soak-${__VU}-${__ITER}-${Date.now()}`;
  const res = http.post(
    `${BASE_URL}/v1/transfers`,
    JSON.stringify({
      source_account_id: data.acctA,
      destination_account_id: data.acctB,
      amount: "0.01",
      currency: "EUR",
      reference: "k6 soak",
    }),
    { headers: authHeaders(data.tokenA, key) }
  );
  check(res, { "soak transfer 201": (r) => r.status === 201 });
  sleep(0.5);
}
