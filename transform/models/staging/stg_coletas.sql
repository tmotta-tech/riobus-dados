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
