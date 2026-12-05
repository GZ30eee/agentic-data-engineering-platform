select product_id,
       product_name,
       sum(quantity)                  as units_sold,
       round(sum(total_amount)::numeric, 2) as revenue,
       round(avg(unit_price)::numeric, 2)   as avg_unit_price
from {{ ref('stg_sales') }}
group by product_id, product_name
