select order_date, line_id, sum(bottles) as bottles
from {{ source('erp', 'orders') }}
group by order_date, line_id
