from fastapi import APIRouter, Depends, HTTPException, status
from redis import RedisError

from src.models.users import User
from src.users.get_user import get_current_user

from .schema import StatsRead
from .service import get_stats

app = APIRouter(prefix="/stats", tags=["stats"])


@app.get("", response_model=StatsRead)
async def stats(_: User = Depends(get_current_user)):
    try:
        return await get_stats()
    except RedisError:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Statistics are unavailable"
        )