-- Até 21/12/2026 a coleta dos ônibus apontava para /gps/sppo, já desativado pela
-- Prefeitura. Aqueles 404 são da nossa configuração, não da fonte: ficam no bronze,
-- mas não entram na saúde das fontes.
select
    coleta_id,
    fonte,
    coletado_em,
    (coletado_em at time zone 'America/Sao_Paulo')  as coletado_em_local,
    status,
    http_status,
    bytes,
    duracao_ms,
    recebidos,
    validos,
    descartados,
    motivos_descarte,
    erro
from {{ source('bronze', 'coletas') }}
where fonte <> 'sppo'
