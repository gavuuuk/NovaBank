import fastapi

from src.accounts.router import app as accounts_app
from src.middleware import setup_middleware
from src.notifications.router import app as notifications_app
from src.stats.router import app as stats_app
from src.transactions.router import app as transactions_app
from src.users.router import app as user_app

app = fastapi.FastAPI(title="NovaBank")
setup_middleware(app)
app.include_router(user_app)
app.include_router(accounts_app)
app.include_router(transactions_app)
app.include_router(notifications_app)
app.include_router(stats_app)


@app.get("/echo", tags=["system"])
async def echo():
    return True