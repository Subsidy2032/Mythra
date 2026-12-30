"""Shared base for Local platform clients, which run open-weight models on this machine's GPU.

Their libraries are the server's optional "local" extra (see docs/local-models.md), so modules here import
them only when a model is first run. Each client lists the ones its models need in LIBRARIES, so a server without
the extra (a release's ready-made images) lists those models as not installed instead of failing when a step runs.
tests/test_client_libraries.py keeps each list in step with what the client's modules here import.
"""

from server.clients.base_client import BaseClient, InputT, OutputT


class LocalClient(BaseClient[InputT, OutputT], platform="local", default_voice="af_heart"):
    """Shared base for clients of models that run locally. Speakers without a voice get af_heart, Kokoro's
    best-graded voice (local_speech_client.py)."""

    WITHOUT_LIBRARIES = (
        'Not installed on this server: local models need the server\'s "local" extra, which a release\'s ready-made '
        "images leave out (see docs/local-models.md)"
    )
