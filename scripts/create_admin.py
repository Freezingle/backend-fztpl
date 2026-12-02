import asyncio
import getpass

from sqlalchemy import select

from app.core.security import hash_password
from app.db.session import AsyncSessionLocal
from app.models.user import User, UserRole


async def create_admin() -> None:
    email = (await asyncio.to_thread(input, "Admin email: ")).strip().lower()
    full_name = (await asyncio.to_thread(input, "Admin full name: ")).strip()
    password = await asyncio.to_thread(getpass.getpass, "Admin password: ")

    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters")

    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.email == email))
        existing_user = result.scalar_one_or_none()

        if existing_user:
            if existing_user.role == UserRole.ADMIN:
                print("This admin account already exists.")
                return

            raise ValueError("An account with this email already exists as a customer.")

        admin = User(
            email=email,
            full_name=full_name,
            hashed_password=hash_password(password),
            role=UserRole.ADMIN,
            is_superuser=True,
        )

        session.add(admin)
        await session.commit()

        print(f"Admin account created: {email}")


if __name__ == "__main__":
    asyncio.run(create_admin())
