import time

import jwt

ISSUER = "cryptoverse"


def create_token(user_id: int, secret: str, ttl_hours: int) -> str:
    now = int(time.time())
    return jwt.encode(
        {"sub": str(user_id), "iss": ISSUER, "iat": now, "exp": now + ttl_hours * 3600},
        secret,
        algorithm="HS256",
    )


def decode_token(token: str, secret: str) -> int | None:
    try:
        data = jwt.decode(
            token, secret, algorithms=["HS256"], issuer=ISSUER, options={"require": ["exp", "sub", "iss"]}
        )
        return int(data["sub"])
    except (jwt.InvalidTokenError, ValueError, KeyError):
        return None
