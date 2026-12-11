import datetime

from pydantic import BaseModel, ConfigDict, Field

MAX_DEPOSIT = 100_000_000_00


class AccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    number: str
    balance: int = Field(description="Баланс в копейках")
    created_at: datetime.datetime


class DepositCreate(BaseModel):
    amount: int = Field(gt=0, le=MAX_DEPOSIT, description="Сумма в копейках")
    description: str | None = Field(default=None, max_length=255)