select
    transaction_id,
    customer_id,
    product_id,
    product_name,
    coalesce(country, 'Unknown')              as country,
    quantity,
    unit_price,
    total_amount,
    cast(transaction_date as date)            as order_date,
    _source_file                              as source_file,
    _loaded_at                                as loaded_at
from {{ source('warehouse', 'clean_sales') }}
