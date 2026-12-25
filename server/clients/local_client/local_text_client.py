from server.clients.local_client import ollama_text
from server.clients.local_client.local_client import LocalClient
from server.clients.payloads import TextInput
from server.constants.ai_platforms import Model, ModelType

# Ollama tag of each local text model, by its catalog id.
TAGS = {
    "qwen3.5-9b": "qwen3.5:9b",
}

# Why the models can't run where Ollama isn't, in words for the person. It names the setting rather than the address in
# it, which everyone who can choose a model would see.
WITHOUT_OLLAMA = (
    "Not installed on this server: the local text model runs on Ollama, which isn't answering at MYTHRA_OLLAMA_URL. "
    "A release's ready-made images don't include it (see docs/local-models.md)"
)


class LocalTextClient(LocalClient[TextInput, str], model_type=ModelType.TEXT):
    MODELS = (
        Model(
            "local", "qwen3.5-9b", ModelType.TEXT, supports_seed=True,
            notes="Verified against https://ollama.com/library/qwen3.5 (tag qwen3.5:9b) and "
            "https://docs.ollama.com/api/chat on 2026-10-19. Apache 2.0. Takes a seed through Ollama's options.",
        ),
    )

    @classmethod
    def service_missing(cls, model: Model) -> str | None:
        """Why Ollama can't run the model: it isn't answering, or the model isn't pulled into it."""
        tag = TAGS.get(model.id)
        if tag is None:
            # A default kept in the catalog that this client doesn't list any more: Ollama can't be asked about it.
            return None
        pulled = ollama_text.pulled()
        if pulled is None:
            return WITHOUT_OLLAMA
        if tag not in pulled:
            return f"Not installed on this server: Ollama doesn't have {tag} yet; {ollama_text.how_to_pull(tag)}"
        return None

    def generate(self, input_data: TextInput, seed: int | None = None) -> str:
        return ollama_text.chat(TAGS[self.model.id], input_data.prompt, seed, think=input_data.reasoning)
