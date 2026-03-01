from sqlalchemy import Column, Integer, String, BigInteger, Float, Boolean, DateTime, ForeignKey, Text
from sqlalchemy.orm import relationship, Mapped, mapped_column
from datetime import datetime
from bot.utils.time_utils import get_local_time
from bot.database.core import Base
from sqlalchemy import UniqueConstraint
from sqlalchemy import Integer, String, Float, DateTime, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from datetime import datetime

class User(Base):
    __tablename__ = 'users'

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # Telegram User ID
    username: Mapped[str] = mapped_column(String, nullable=True)
    full_name: Mapped[str] = mapped_column(String, nullable=True)
    language_code: Mapped[str] = mapped_column(String, nullable=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime, default=get_local_time)

    orders = relationship("Order", back_populates="user")

class Order(Base):
    __tablename__ = 'orders'

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('users.id'))
    
    recipient_username: Mapped[str] = mapped_column(String, nullable=False)
    stars_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    price_amount: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String, default="USD")
    attempts = Column(Integer, default=0)
    
    status: Mapped[str] = mapped_column(String, default="pending") # pending, paid, completed, cancelled
    created_at: Mapped[datetime] = mapped_column(DateTime, default=get_local_time)
    
    user = relationship("User", back_populates="orders")
    transaction = relationship("Transaction", back_populates="order", uselist=False)

class Transaction(Base):
    __tablename__ = 'transactions'

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(Integer, ForeignKey('orders.id'))
    
    provider_payment_id: Mapped[str] = mapped_column(String, nullable=True)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=get_local_time)

    order = relationship("Order", back_populates="transaction")

class AppConfig(Base):
    __tablename__ = 'app_config'
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=get_local_time)

class PaymentReservation(Base):
    __tablename__ = 'payment_reservations'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(Integer, ForeignKey('orders.id'), index=True)
    base_amount_uzs: Mapped[int] = mapped_column(Integer, nullable=False)
    assigned_amount_uzs: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String, default="reserved")  # reserved|confirmed|cancelled|expired
    created_at: Mapped[datetime] = mapped_column(DateTime, default=get_local_time)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    order = relationship("Order")
