{# Minutes since 1970-01-01 for a timestamp column, in the warehouse's own dialect. #}
{% macro epoch_minute(ts) -%}
  {%- if target.type == 'duckdb' -%}
    CAST(epoch({{ ts }}) / 60 AS BIGINT)
  {%- else -%}
    CAST(unix_timestamp({{ ts }}) / 60 AS BIGINT)
  {%- endif -%}
{%- endmacro %}

{% macro minutes_between(a, b) -%}
  ({{ epoch_minute(b) }} - {{ epoch_minute(a) }})
{%- endmacro %}
