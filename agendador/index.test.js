import assert from "node:assert/strict";
import test from "node:test";

import agendador, { disparar, workflowsDaVez } from "./index.js";

test("relatório só na primeira marca de cada 3 horas", () => {
  assert.deepEqual(workflowsDaVez(new Date("2026-12-21T03:00:00Z")), ["coleta.yml", "relatorio.yml"]);
  assert.deepEqual(workflowsDaVez(new Date("2026-12-21T03:10:00Z")), ["coleta.yml"]);
  assert.deepEqual(workflowsDaVez(new Date("2026-12-21T04:00:00Z")), ["coleta.yml"]);
});

test("envia o token e o ref", async () => {
  let pedido;
  await disparar("coleta.yml", "segredo", async (url, opcoes) => {
    pedido = { url, ...opcoes };
    return new Response(null, { status: 204 });
  });
  assert.match(pedido.url, /workflows\/coleta\.yml\/dispatches$/);
  assert.equal(pedido.headers.Authorization, "Bearer segredo");
  assert.equal(pedido.body, '{"ref":"main"}');
});

test("token recusado faz a execução falhar", async (t) => {
  t.mock.method(globalThis, "fetch", async () => new Response("Bad credentials", { status: 401 }));
  await assert.rejects(
    agendador.scheduled({ scheduledTime: Date.parse("2026-12-21T04:10:00Z") }, { GITHUB_TOKEN: "x" }),
    /coleta\.yml: HTTP 401/,
  );
});
