// k6 Stress Test — Progressive ramp-up to observe DB lock contention & breaking point
import http from "k6/http";
import { check, sleep } from "k6";
import { BASE_URL, authHeaders, bootstrapSyntheticPair } from "./common.js";

export const options = {
  stages: [
    { duration: "30s", target: 20 },
    { duration: "1m", target: 50 },
    { duration: "1m", target: 100 },
    { duration: "30s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.05"],
  },
};

export function setup() {
  return bootstrapSyntheticPair("stress");
}

export default function (data) {
  const key = `stress-${__VU}-${__ITER}-${Date.now()}`;
  const res = http.post(
    `${BASE_URL}/v1/transfers`,
    JSON.stringify({
      source_account_id: data.acctA,
      destination_account_id: data.acctB,
      amount: "0.05",
      currency: "EUR",
      reference: "k6 stress",
    }),
    { headers: authHeaders(data.tokenA, key) }
  );
  check(res, { "posted or controlled 503": (r) => r.status === 201 || r.status === 503 });
  sleep(0.1);
}
