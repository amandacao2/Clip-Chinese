"""Registration, login and refresh-token rotation with reuse detection."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ConflictError, UnauthorizedError
from app.core.logging import get_logger
from app.core.security import (
    create_access_token,
    hash_password,
    hash_token,
    needs_rehash,
    new_refresh_token,
    verify_password,
)
from app.models import RefreshToken, ScriptPref, User
from app.repositories.users import RefreshTokenRepository, UserRepository

log = get_logger(__name__)


@dataclass
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int


def normalize_email(email: str) -> str:
    return email.strip().lower()


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.s = session
        self.settings = settings
        self.users = UserRepository(session)
        self.tokens = RefreshTokenRepository(session)

    async def register(self, email: str, password: str) -> tuple[User, TokenPair]:
        email = normalize_email(email)
        if await self.users.by_email(email):
            raise ConflictError("An account with this email already exists")
        user = User(email=email, password_hash=hash_password(password))
        try:
            await self.users.add(user)
        except IntegrityError as exc:
            await self.s.rollback()
            raise ConflictError("An account with this email already exists") from exc
        pair = await self._issue(user.id, family_id=uuid.uuid4())
        await self.s.commit()
        log.info("user_registered", user_id=str(user.id))
        return user, pair

    async def login(self, email: str, password: str) -> TokenPair:
        user = await self.users.by_email(normalize_email(email))
        if not verify_password(user.password_hash if user else None, password) or user is None:
            raise UnauthorizedError("Invalid email or password")
        if needs_rehash(user.password_hash):
            user.password_hash = hash_password(password)
        pair = await self._issue(user.id, family_id=uuid.uuid4())
        await self.s.commit()
        return pair

    async def refresh(self, refresh_token: str) -> TokenPair:
        now = datetime.now(UTC)
        row = await self.tokens.by_hash(hash_token(refresh_token))
        if row is None:
            raise UnauthorizedError("Invalid refresh token")
        if row.revoked_at is not None:
            # Reuse of a rotated token: assume theft and kill the whole family.
            await self.tokens.revoke_family(row.family_id, now)
            await self.s.commit()
            log.warning("refresh_token_reuse", user_id=str(row.user_id))
            raise UnauthorizedError("Refresh token reused; please sign in again")
        if row.expires_at <= now:
            raise UnauthorizedError("Refresh token expired")
        row.revoked_at = now
        pair = await self._issue(row.user_id, family_id=row.family_id)
        await self.s.commit()
        return pair

    async def logout(self, refresh_token: str) -> None:
        row = await self.tokens.by_hash(hash_token(refresh_token))
        if row is not None:
            await self.tokens.revoke_family(row.family_id, datetime.now(UTC))
            await self.s.commit()

    async def update_prefs(self, user: User, script_pref: ScriptPref | None) -> User:
        if script_pref is not None:
            user.script_pref = script_pref
        await self.s.commit()
        return user

    async def _issue(self, user_id: uuid.UUID, family_id: uuid.UUID) -> TokenPair:
        st = self.settings
        access = create_access_token(
            user_id, st.jwt_secret.get_secret_value(), st.jwt_algorithm, st.access_token_ttl_s
        )
        refresh = new_refresh_token()
        await self.tokens.add(
            RefreshToken(
                user_id=user_id,
                token_hash=hash_token(refresh),
                family_id=family_id,
                expires_at=datetime.now(UTC) + timedelta(seconds=st.refresh_token_ttl_s),
            )
        )
        return TokenPair(access, refresh, st.access_token_ttl_s)
