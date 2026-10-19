"""Shared base for Local platform clients, which run open-weight models on this machine's GPU.

Their libraries are the server's optional "local" extra (see docs/local-models.md), so modules here import
them only when a model is first run.
"""

from server.clients.base_client import BaseClient, InputT, OutputT


class LocalClient(BaseClient[InputT, OutputT], platform="local"):
    """Shared base for clients of models that run locally."""
