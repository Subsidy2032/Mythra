from server.clients.local_client import ollama_text
from server.clients.local_client.local_client import LocalClient
from server.clients.payloads import TextInput
from server.constants.ai_platforms import Model, ModelType

# Ollama tag of each local text model, by its catalog id.
TAGS = {
    "qwen3.5-9b": "qwen3.5:9b",
}

# Why the models can't run where Ollama isn't, in words for the person.
WITHOUT_OLLAMA = (
    f"Not installed on this server: the local text model {ollama_text.NOT_ANSWERING}. "
    "A release's ready-made images don't include it (see docs/local-models.md)"
)

# Why they can't run while the address isn't one that's asked (ollama_text.address()). The address isn't shown, nor
# what's wrong with it, which the log says once a step or a suggestion calls the model: everyone who can choose a model
# sees this.
BAD_ADDRESS = (
    "Not installed on this server: the local text model runs on Ollama, and the address in MYTHRA_OLLAMA_URL isn't "
    "one Mythra can ask. It has to be like http://host:11434, with no user name, password or ?query (see "
    "docs/local-models.md)"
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
        """Why Ollama can't run the model: its address isn't one that's asked, it isn't answering, or the model isn't
        pulled into it."""
        tag = TAGS.get(model.id)
        if tag is None:
            # One this client has no tag for any more, so Ollama can't be asked about it; still_runs says it can't run.
            return None
        try:
            ollama_text.address()
        except ollama_text.OllamaError:
            return BAD_ADDRESS
        pulled = ollama_text.pulled()
        if pulled is None:
            return WITHOUT_OLLAMA
        if tag not in pulled:
            return f"Not installed on this server: {ollama_text.not_pulled(tag)}"
        return None

    @classmethod
    def still_runs(cls, model_id: str) -> bool:
        # generate() looks the model's tag up by its ID.
        return model_id in TAGS

    def generate(self, input_data: TextInput, seed: int | None = None) -> str:
        return ollama_text.chat(TAGS[self.model.id], input_data.prompt, seed, think=input_data.reasoning)
