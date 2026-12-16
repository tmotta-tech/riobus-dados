-- Toda posição precisa vir de uma coleta registrada.
select p.coleta_id
from {{ ref('stg_posicoes') }} p
left join {{ ref('stg_coletas') }} c using (coleta_id)
where c.coleta_id is null
