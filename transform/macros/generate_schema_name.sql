{# Usa o nome do schema configurado (silver/gold) sem prefixar com o schema do alvo. #}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {{ custom_schema_name if custom_schema_name else target.schema }}
{%- endmacro %}
