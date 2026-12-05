select order_date,
       count(*)                       as orders,
       sum(quantity)                  as units,
       round(sum(total_amount)::numeric, 2) as revenue
from {{ ref('stg_sales') }}
group by order_date
