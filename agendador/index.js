/**
 * Dispara os workflows do RioBus Dados na hora certa.
 *
 * O agendador do GitHub Actions pulava a maioria das execuções: pedidas a cada
 * 10 minutos, rodavam a cada 5 horas, em média. O cron da Cloudflare chama a API
 * do GitHub (workflow_dispatch); a coleta continua rodando no Actions.
 */
const REPO = "tmotta-tech/riobus-dados";

/** A coleta roda sempre; o relatório, na primeira marca de cada 3 horas (UTC). */
export function workflowsDaVez(data) {
  const relatorio = data.getUTCMinutes() < 10 && data.getUTCHours() % 3 === 0;
  return relatorio ? ["coleta.yml", "relatorio.yml"] : ["coleta.yml"];
}

export async function disparar(workflow, token, buscar = fetch) {
  const resposta = await buscar(`https://api.github.com/repos/${REPO}/actions/workflows/${workflow}/dispatches`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "riobus-dados-agendador",
    },
    body: JSON.stringify({ ref: "main" }),
  });
  if (!resposta.ok) throw new Error(`${workflow}: HTTP ${resposta.status} ${(await resposta.text()).slice(0, 200)}`);
}

export default {
  async scheduled(evento, env) {
    const resultados = await Promise.allSettled(
      workflowsDaVez(new Date(evento.scheduledTime)).map((w) => disparar(w, env.GITHUB_TOKEN)),
    );
    const falhas = resultados.filter((r) => r.status === "rejected").map((r) => r.reason.message);
    // Lançar o erro faz a execução aparecer como falha no painel da Cloudflare.
    if (falhas.length) throw new Error(falhas.join(" | "));
  },
};
