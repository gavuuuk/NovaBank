import datetime

from pydantic import BaseModel, ConfigDict, Field

from src.accounts.schema import MAX_DEPOSIT
from src.models.transactions import TransactionType


class TransferCreate(BaseModel):
    from_account_id: int = Field(description="Id вашего счёта, с которого списываем")
    to_account_number: str = Field(
        pattern=r"^\d{16}$", description="16-значный номер счёта получателя"
    )
    amount: int = Field(gt=0, le=MAX_DEPOSIT, description="Сумма в копейках")
    description: str | None = Field(default=None, max_length=255)


class TransactionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    type: TransactionType
    amount: int
    from_account_id: int | None
    to_account_id: int
    description: str | None
    created_at: datetime.datetime