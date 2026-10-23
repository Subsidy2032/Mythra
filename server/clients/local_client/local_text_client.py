from server.clients.local_client import ollama_text
from server.clients.local_client.local_client import LocalClient
from server.clients.payloads import TextInput
from server.constants.ai_platforms import ModelType

# Ollama tag of each local text model, by its catalog id.
TAGS = {
    "qwen3.5-9b": "qwen3.5:9b",
}


class LocalTextClient(LocalClient[TextInput, str], model_type=ModelType.TEXT):
    def generate(self, input_data: TextInput, seed: int | None = None) -> str:
        return ollama_text.chat(TAGS[self.model.id], input_data.prompt, seed, think=input_data.reasoning)
