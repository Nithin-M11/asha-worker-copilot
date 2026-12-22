import getpass
import secrets
import hashlib
from pathlib import Path

users = [
    ("asha1", "ASHA Worker"),
    ("supervisor1", "PHC Supervisor")
]

output = ["[users]"]

for username, role in users:
    print(f"\nSet a new password for {role} ({username})")
    password = getpass.getpass("Enter password: ")

    salt = secrets.token_hex(16)

    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        200000
    ).hex()

    output.append(
        f'\n[users.{username}]\n'
        f'role = "{role}"\n'
        f'salt = "{salt}"\n'
        f'password_hash = "{password_hash}"\n'
    )

Path(".streamlit").mkdir(exist_ok=True)
Path(".streamlit/secrets.toml").write_text(
    "\n".join(output),
    encoding="utf-8"
)

print("\nAccounts reset successfully!")