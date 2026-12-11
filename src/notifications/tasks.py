from sqlalchemy import select

from src.celery_app import celery
from src.db_sync import SyncSession
from src.models.accounts import Account
from src.models.notifications import Notification
from src.models.transactions import Transaction


def format_rub(kopecks: int) -> str:
    return f"{kopecks // 100}.{kopecks % 100:02d} ₽"


def mask(number: str) -> str:
    return f"****{number[-4:]}"


@celery.task(name="notifications.create_transfer_notifications")
def create_transfer_notifications(transaction_id: int) -> None:
    with SyncSession() as session:
        tx = session.get(Transaction, transaction_id)
        if tx is None or tx.from_account_id is None:
            return

        already = session.scalar(
            select(Notification.id).where(Notification.transaction_id == tx.id)
        )
        if already:
            return

        sender = session.get(Account, tx.from_account_id)
        receiver = session.get(Account, tx.to_account_id)
        amount = format_rub(tx.amount)

        session.add_all(
            [
                Notification(
                    user_id=sender.user_id,
                    transaction_id=tx.id,
                    message=f"Вы перевели {amount} на счёт {mask(receiver.number)}",
                ),
                Notification(
                    user_id=receiver.user_id,
                    transaction_id=tx.id,
                    message=f"Вам поступил перевод {amount} со счёта {mask(sender.number)}",
                ),
            ]
        )
        session.commit()