import datetime
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.accounts.cache import invalidate_accounts
from src.db import get_session
from src.models.accounts import Account
from src.models.transactions import Transaction, TransactionType
from src.models.users import User
from src.notifications.tasks import create_transfer_notifications
from src.users.get_user import get_current_user
from src.utils import escape_like

from .schema import TransactionRead, TransferCreate

logger = logging.getLogger(__name__)

app = APIRouter(prefix="/transactions", tags=["transactions"])


@app.post(
    "/transfer",
    response_model=TransactionRead,
    status_code=status.HTTP_201_CREATED,
)
async def transfer(
    data: TransferCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    to_id = await session.scalar(
        select(Account.id).where(Account.number == data.to_account_number)
    )
    if to_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recipient account not found")
    if to_id == data.from_account_id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Cannot transfer to the same account"
        )

    accounts = await session.scalars(
        select(Account)
        .where(Account.id.in_([data.from_account_id, to_id]))
        .order_by(Account.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    by_id = {a.id: a for a in accounts}

    sender = by_id.get(data.from_account_id)
    receiver = by_id.get(to_id)
    if sender is None or sender.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sender account not found")
    if receiver is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recipient account not found")

    if sender.balance < data.amount:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Insufficient funds")

    sender.balance -= data.amount
    receiver.balance += data.amount

    tx = Transaction(
        type=TransactionType.transfer,
        amount=data.amount,
        from_account_id=sender.id,
        to_account_id=receiver.id,
        description=data.description or "Перевод",
    )
    session.add(tx)
    await session.commit()
    await invalidate_accounts(sender.user_id, receiver.user_id)
    try:
        create_transfer_notifications.delay(tx.id)
    except Exception:
        logger.exception("Could not enqueue notification task")
    return tx

def own_transactions(user: User):
    my_accounts = select(Account.id).where(Account.user_id == user.id)
    return select(Transaction).where(
        or_(
            Transaction.from_account_id.in_(my_accounts),
            Transaction.to_account_id.in_(my_accounts),
        )
    )

def day_start(day: datetime.date) -> datetime.datetime:
    return datetime.datetime.combine(
        day, datetime.time.min, tzinfo=datetime.UTC
    )

@app.get("", response_model=list[TransactionRead])
async def history(
    tx_type: TransactionType | None = Query(None, alias="type"),
    date_from: datetime.date | None = Query(None, description="Начиная с даты (UTC), YYYY-MM-DD"),
    date_to: datetime.date | None = Query(None, description="По дату включительно (UTC), YYYY-MM-DD"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "date_from must not be later than date_to"
        )

    stmt = own_transactions(user)
    if tx_type:
        stmt = stmt.where(Transaction.type == tx_type)
    if date_from:
        stmt = stmt.where(Transaction.created_at >= day_start(date_from))
    if date_to:
        stmt = stmt.where(
            Transaction.created_at < day_start(date_to + datetime.timedelta(days=1))
        )

    stmt = (
        stmt.order_by(Transaction.created_at.desc(), Transaction.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return (await session.scalars(stmt)).all()

@app.get("/search", response_model=list[TransactionRead])
async def search_transactions(
    q: str = Query(min_length=1, max_length=100, description="Часть описания операции"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    stmt = (
        own_transactions(user)
        .where(Transaction.description.ilike(f"%{escape_like(q)}%", escape="\\"))
        .order_by(Transaction.created_at.desc(), Transaction.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return (await session.scalars(stmt)).all()