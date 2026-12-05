select customer_id,
       count(*)                       as orders,
       round(sum(total_amount)::numeric, 2) as lifetime_value,
       min(order_date)                as first_order,
       max(order_date)                as last_order
from {{ ref('stg_sales') }}
group by customer_id
