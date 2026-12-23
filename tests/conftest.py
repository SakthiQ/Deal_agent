"""Tests never touch the real Neon project, even when .env names one. An empty variable beats .env."""

import os

for name in (
    "DATABASE_URL",
    "DATABASE_URL_UNPOOLED",
    "NEON_AUTH_BASE_URL",
    "NEON_AUTH_JWKS_URL",
    "NEON_REALTIME_URL",
    "NEON_REALTIME_SECRET",
):
    os.environ[name] = ""
