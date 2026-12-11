import secrets


def generate_account_number() -> str:
    return "".join(str(secrets.randbelow(10)) for _ in range(16))