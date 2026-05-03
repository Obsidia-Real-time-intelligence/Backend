"""Supabase service-role client for backend workers.

Service-role bypasses RLS — only use server-side, never expose the key.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

from supabase import create_client, Client

logger = logging.getLogger("supabase")

_client: Optional[Client] = None


def get_supabase() -> Client:
    """Lazy-init service-role client. Reads from env."""
    global _client
    if _client is not None:
        return _client

    url = os.environ.get("SUPABASE_URL") or os.environ.get("NEXT_PUBLIC_SUPABASE_URL")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key:
        raise RuntimeError(
            "Set SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY env vars. "
            "Service-role key is in: Supabase dashboard → Settings → API → service_role"
        )

    _client = create_client(url, key)
    return _client
