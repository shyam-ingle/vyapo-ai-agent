"""The caller's address, for rate limits."""
import os


def client_ip(request) -> str:
    """Behind Render's proxy the socket address is the proxy's. Cloudflare, in front of Render, sets
    CF-Connecting-IP. X-Forwarded-For is not used because a caller can add to it. Elsewhere only the
    socket address is trusted."""
    if os.getenv("RENDER"):   # set by Render itself
        forwarded = request.headers.get("cf-connecting-ip", "").strip()
        if forwarded:
            return forwarded[:64]
    return request.client.host if request.client else ""
