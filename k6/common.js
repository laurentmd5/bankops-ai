// Shared k6 helpers for BankOps AI synthetic load testing
import http from "k6/http";
import { check } from "k6";

export const BASE_URL = __ENV.BANKOPS_BASE_URL || "http://127.0.0.1:8000";

export function authHeaders(token, idempotencyKey = null) {
  const headers = {
    "Content-Type": "application/json",
    Authorization: `Bearer ${token}`,
  };
  if (idempotencyKey) {
    headers["Idempotency-Key"] = idempotencyKey;
  }
  return headers;
}

export function bootstrapSyntheticPair(prefix) {
  const suffix = `${prefix}-${Date.now()}-${Math.floor(Math.random() * 100000)}`;
  const emailA = `k6-${suffix}-a@synthetic.bankops.local`;
  const emailB = `k6-${suffix}-b@synthetic.bankops.local`;
  const password = "SyntheticK6Password123!";

  http.post(
    `${BASE_URL}/v1/auth/register`,
    JSON.stringify({ email: emailA, password, full_name: "K6 Alice Synthetic" }),
    { headers: { "Content-Type": "application/json" } }
  );
  http.post(
    `${BASE_URL}/v1/auth/register`,
    JSON.stringify({ email: emailB, password, full_name: "K6 Bob Synthetic" }),
    { headers: { "Content-Type": "application/json" } }
  );

  const tokenA = http
    .post(`${BASE_URL}/v1/auth/login`, JSON.stringify({ email: emailA, password }), {
      headers: { "Content-Type": "application/json" },
    })
    .json("access_token");

  const tokenB = http
    .post(`${BASE_URL}/v1/auth/login`, JSON.stringify({ email: emailB, password }), {
      headers: { "Content-Type": "application/json" },
    })
    .json("access_token");

  const acctA = http
    .post(`${BASE_URL}/v1/accounts`, JSON.stringify({ currency: "EUR" }), {
      headers: authHeaders(tokenA),
    })
    .json("id");

  const acctB = http
    .post(`${BASE_URL}/v1/accounts`, JSON.stringify({ currency: "EUR" }), {
      headers: authHeaders(tokenB),
    })
    .json("id");

  // Fund Account A generously with synthetic EUR for load iterations
  const depResp = http.post(
    `${BASE_URL}/v1/deposits`,
    JSON.stringify({ account_id: acctA, amount: "50000.00", currency: "EUR" }),
    { headers: authHeaders(tokenA, `k6-init-${suffix}`) }
  );
  check(depResp, { "initial synthetic deposit succeeded": (r) => r.status === 201 });

  return { tokenA, tokenB, acctA, acctB };
}
