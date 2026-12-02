import asyncio

import aiohttp


class ModelUnavailable(Exception):
    pass


class Ollama:
    def __init__(self, session: aiohttp.ClientSession, base_url: str, model: str):
        self.session = session
        self.base_url = base_url
        self.model = model
        self.capacity = asyncio.Semaphore(2)

    async def chat(self, messages: list[dict[str, str]]) -> str:
        try:
            async with self.capacity, self.session.post(
                f"{self.base_url}/api/chat",
                json={
                    "model": self.model,
                    "messages": messages,
                    "stream": False,
                    "think": False,
                    "options": {"num_ctx": 8192, "num_predict": 350, "temperature": 0.6},
                },
            ) as response:
                response.raise_for_status()
                body = await response.json()
            content = body["message"]["content"].strip()
        except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise ModelUnavailable(f"Ollama chat failed ({type(error).__name__})") from None
        if not content:
            raise ModelUnavailable("Ollama returned an empty reply")
        return content[:3000]

