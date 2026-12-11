from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.db import get_session
from src.models.accounts import Account
from src.models.transactions import Transaction, TransactionType
from src.models.users import User
from src.users.get_user import get_current_user

from .cache import get_cached_accounts, invalidate_accounts, set_cached_accounts
from .schema import AccountRead, DepositCreate
from .utils import generate_account_number

app = APIRouter(prefix="/accounts", tags=["accounts"])


@app.post("", response_model=AccountRead, status_code=status.HTTP_201_CREATED)
async def create_account(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    for _ in range(5):
        account = Account(user_id=user.id, number=generate_account_number())
        try:
            async with session.begin_nested():
                session.add(account)
                await session.flush()
        except IntegrityError:
            continue
        await session.commit()
        await invalidate_accounts(user.id)
        return account
    raise HTTPException(
        status.HTTP_500_INTERNAL_SERVER_ERROR, "Could not generate account number"
    )


@app.get("", response_model=list[AccountRead])
async def list_accounts(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    cached = await get_cached_accounts(user.id)
    if cached is not None:
        return cached

    result = await session.scalars(
        select(Account).where(Account.user_id == user.id).order_by(Account.id)
    )
    accounts = [AccountRead.model_validate(a) for a in result.all()]
    await set_cached_accounts(user.id, accounts)
    return accounts


@app.get("/{account_id}", response_model=AccountRead)
async def get_account(
    account_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    account = await session.scalar(
        select(Account).where(Account.id == account_id, Account.user_id == user.id)
    )
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")
    return account


@app.post("/{account_id}/deposit", response_model=AccountRead)
async def deposit(
    account_id: int,
    data: DepositCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    account = await session.scalar(
        update(Account)
        .where(Account.id == account_id, Account.user_id == user.id)
        .values(balance=Account.balance + data.amount)
        .returning(Account)
    )
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")

    session.add(
        Transaction(
            type=TransactionType.deposit,
            amount=data.amount,
            to_account_id=account.id,
            description=data.description or "Пополнение счёта",
        )
    )
    await session.commit()
    await invalidate_accounts(user.id)
    return account