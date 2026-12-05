-- Why rows were quarantined, per source file: feeds the "data quality" view of the BI layer.
select _source_file as source_file,
       reason,
       count(*)     as rows_quarantined
from {{ source('warehouse', 'quarantine_sales') }}
group by _source_file, reason
