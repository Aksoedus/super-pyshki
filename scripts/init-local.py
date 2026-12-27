"""Create ignored local Compose configuration and a bootstrap secret without echo."""

import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    secret_directory = ROOT / ".local/secrets"
    secret_directory.mkdir(parents=True, exist_ok=True)
    secret_file = secret_directory / "postgres-bootstrap.txt"
    try:
        with secret_file.open("x", encoding="utf-8") as stream:
            stream.write(secrets.token_urlsafe(48) + "\n")
        print("Created local PostgreSQL bootstrap secret (not displayed).")
    except FileExistsError:
        print("Existing PostgreSQL bootstrap secret preserved.")
    env = ROOT / ".env"
    try:
        with env.open("x", encoding="utf-8") as stream:
            stream.write((ROOT / ".env.example").read_text(encoding="utf-8"))
        print("Created .env with public configuration and empty future placeholders.")
    except FileExistsError:
        print("Existing .env preserved.")
    print("No OS permissions, certificate trust or system settings were changed.")


if __name__ == "__main__":
    main()
