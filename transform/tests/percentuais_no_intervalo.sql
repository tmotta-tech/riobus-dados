select * from {{ ref('fct_frescor_coleta') }}
where pct_recentes not between 0 and 100
   or recentes + defasados + fantasmas <> veiculos
