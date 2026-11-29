import argparse
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.session import get_engine
from app.models.user import User


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Promote an existing user to platform administrator."
    )
    parser.add_argument(
        "user_id",
        help="Exact UUID of the existing user to promote.",
    )
    args = parser.parse_args()

    try:
        user_id = UUID(args.user_id)
    except ValueError:
        parser.error("user_id must be a valid UUID.")

    with Session(get_engine()) as db:
        user = db.query(User).filter(User.id == user_id).first()

        if user is None:
            raise SystemExit("No user found with that UUID.")

        if user.is_platform_admin:
            print("This user is already a platform administrator.")
            return

        print(f"Name:  {user.full_name}")
        print(f"Email: {user.email}")
        print(f"User:  {user.id}")
        print()
        confirmation = input(
            "Type PROMOTE to grant platform administrator access: "
        )

        if confirmation != "PROMOTE":
            print("Promotion cancelled.")
            return

        user.is_platform_admin = True
        db.commit()

        print("Platform administrator permission granted.")


if __name__ == "__main__":
    main()
