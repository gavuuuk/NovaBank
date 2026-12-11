from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.db import get_session
from src.models.users import User
from src.utils import escape_like

from .get_user import get_current_user
from .schema import Token, UserCreate, UserLogin, UserPublic, UserRead
from .utils import create_access_token, hash_password, verify_password

app = APIRouter(prefix="/users", tags=["users"])


@app.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def register(
    user_data: UserCreate,
    session: AsyncSession = Depends(get_session),
):
    exists = await session.scalar(
        select(User.id).where(User.username == user_data.username)
    )
    if exists:
        raise HTTPException(status.HTTP_409_CONFLICT, "Username already taken")

    user = User(
        username=user_data.username,
        name=user_data.name,
        surname=user_data.surname,
        password=hash_password(user_data.password),
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Username already taken")
    await session.refresh(user)
    return user


@app.post("/login", response_model=Token)
async def login(
    data: UserLogin,
    session: AsyncSession = Depends(get_session),
):
    user = await session.scalar(select(User).where(User.username == data.username))
    if user is None or not verify_password(data.password, user.password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong username or password")
    return Token(access_token=create_access_token(user.id))


@app.get("/me", response_model=UserRead)
async def me(user: User = Depends(get_current_user)):
    return user


@app.get("/search", response_model=list[UserPublic])
async def search_users(
    q: str = Query(min_length=1, max_length=100, description="Часть имени, фамилии или логина"),
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    _: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    pattern = f"%{escape_like(q)}%"
    stmt = (
        select(User)
        .where(
            or_(
                User.name.ilike(pattern, escape="\\"),
                User.surname.ilike(pattern, escape="\\"),
                User.username.ilike(pattern, escape="\\"),
            )
        )
        .order_by(User.surname, User.name, User.id)
        .limit(limit)
        .offset(offset)
    )
    return (await session.scalars(stmt)).all()