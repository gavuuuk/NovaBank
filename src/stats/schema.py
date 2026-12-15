from pydantic import BaseModel


class StatsRead(BaseModel):
    total_requests: int
    average_time_ms: float
    by_status: dict[str, int]
    by_endpoint: dict[str, int]