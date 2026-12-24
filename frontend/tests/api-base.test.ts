import assert from "node:assert/strict";
import test from "node:test";
import { apiBase, problemMessage } from "../lib/api/base.ts";

test("API address works with and without /api/v1", () => {
  assert.equal(apiBase(undefined), "/api/v1");
  assert.equal(apiBase(""), "/api/v1");
  assert.equal(apiBase("/api/v1"), "/api/v1");
  assert.equal(apiBase("http://localhost:8000"), "http://localhost:8000/api/v1");
  assert.equal(apiBase("http://localhost:8000/"), "http://localhost:8000/api/v1");
  assert.equal(apiBase("http://localhost:8000/api/v1/"), "http://localhost:8000/api/v1");
});

test("the most specific problem text is shown", () => {
  assert.equal(problemMessage({ title: "Conflict", detail: "Поле занято" }, 409), "Поле занято");
  assert.equal(
    problemMessage({ detail: "Ошибка", errors: [{ msg: "Value error, Дата неверна" }] }, 422),
    "Дата неверна",
  );
  assert.equal(problemMessage(null, 502), "HTTP 502");
});
