from server.clients.local_client import ollama_text
from server.clients.local_client.local_client import LocalClient
from server.clients.payloads import TextInput
from server.constants.ai_platforms import Model, ModelType

# Ollama tag of each local text model, by its catalog id.
TAGS = {
    "qwen3.5-9b": "qwen3.5:9b",
}


class LocalTextClient(LocalClient[TextInput, str], model_type=ModelType.TEXT):
    MODELS = (
        Model(
            "local", "qwen3.5-9b", ModelType.TEXT, supports_seed=True,
            notes="Verified against https://ollama.com/library/qwen3.5 (tag qwen3.5:9b) and "
            "https://docs.ollama.com/api/chat on 2026-10-19. Apache 2.0. Takes a seed through Ollama's options.",
        ),
    )

    def generate(self, input_data: TextInput, seed: int | None = None) -> str:
        return ollama_text.chat(TAGS[self.model.id], input_data.prompt, seed, think=input_data.reasoning)
