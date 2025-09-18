select line_id, start_time, end_time, reason
from {{ source('mes', 'downtime_events') }}
