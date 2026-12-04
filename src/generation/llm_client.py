import logging
import os
import time
import uuid
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
API_URL = "https://api.giga.chat/v1"
# Эндпоинты GigaChat подписаны Russian Trusted Root CA (Минцифры), которого нет в certifi.
OAUTH_CA_BUNDLE = Path(__file__).resolve().parents[2] / "certs" / "russian_trusted_root_ca.cer"
MODEL = "GigaChat-2-Max"
TOKEN_MARGIN_SECONDS = 60
DEFAULT_SCOPE = "GIGACHAT_API_PERS"


class GigaChatClient:
    """Минимальный клиент GigaChat 2 Max: OAuth-токен с кешированием + chat/completions."""

    def __init__(
        self,
        auth_key: str | None = None,
        scope: str | None = None,
        model: str = MODEL,
        timeout: float = 60.0,
    ):
        self.auth_key = auth_key or os.getenv("GIGACHAT_AUTHOR_KEY", "").strip()
        self.scope = scope or os.getenv("GIGACHAT_SCOPE", "").strip() or DEFAULT_SCOPE
        self.model = model
        self.timeout = timeout
        self._access_token: str | None = None
        self._expires_at: float = 0.0

    def _get_access_token(self) -> str:
        if self._access_token and time.time() < self._expires_at - TOKEN_MARGIN_SECONDS:
            return self._access_token

        if not self.auth_key:
            raise RuntimeError(
                "Не задана переменная GIGACHAT_AUTHOR_KEY в .env (Authorization Key из личного кабинета GigaChat)"
            )

        try:
            response = requests.post(
                OAUTH_URL,
                headers={
                    "Authorization": f"Basic {self.auth_key}",
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                    "RqUID": str(uuid.uuid4()),
                },
                data={"scope": self.scope},
                timeout=self.timeout,
                verify=str(OAUTH_CA_BUNDLE) if OAUTH_CA_BUNDLE.exists() else True,
            )
        except requests.exceptions.SSLError as e:
            raise RuntimeError(
                "SSL-ошибка при получении токена GigaChat. Вероятно, не установлен сертификат "
                "Russian Trusted Root CA. Проверка SSL не отключалась."
            ) from e
        except requests.exceptions.RequestException as e:
            raise RuntimeError(f"Сетевая ошибка при получении токена GigaChat: {e}") from e

        if response.status_code != 200:
            raise RuntimeError(
                f"Ошибка авторизации GigaChat: HTTP {response.status_code}. "
                "Проверьте GIGACHAT_AUTHOR_KEY и соответствие GIGACHAT_SCOPE типу ключа "
                f"(текущий scope: {self.scope}). Ответ: {response.text[:200]}"
            )

        data = response.json()
        self._access_token = data["access_token"]
        expires_at_ms = data.get("expires_at")
        self._expires_at = (expires_at_ms / 1000) if expires_at_ms else time.time() + 1800
        logger.info("Получен новый access token GigaChat")
        return self._access_token

    def chat(
        self,
        messages: list[dict],
        temperature: float = 0.3,
        max_tokens: int = 1024,
    ) -> str:
        """Отправляет сообщения в GigaChat и возвращает текст ответа модели."""
        if not messages:
            raise ValueError("messages не может быть пустым")

        for attempt in (1, 2):
            token = self._get_access_token()
            try:
                response = requests.post(
                    f"{API_URL}/chat/completions",
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                    json={
                        "model": self.model,
                        "messages": messages,
                        "temperature": temperature,
                        "max_tokens": max_tokens,
                    },
                    timeout=self.timeout,
                    verify=str(OAUTH_CA_BUNDLE) if OAUTH_CA_BUNDLE.exists() else True,
                )
            except requests.exceptions.RequestException as e:
                raise RuntimeError(f"Сетевая ошибка при запросе к GigaChat: {e}") from e

            if response.status_code == 401 and attempt == 1:
                # Токен мог быть отозван: сбрасываем кеш и один раз повторяем с новым токеном.
                self._access_token = None
                self._expires_at = 0.0
                continue

            if response.status_code != 200:
                raise RuntimeError(
                    f"Ошибка GigaChat API: HTTP {response.status_code}. Ответ: {response.text[:300]}"
                )

            return response.json()["choices"][0]["message"]["content"]

        raise RuntimeError("Не удалось выполнить запрос к GigaChat после обновления токена")


_default_client: GigaChatClient | None = None


def chat(messages: list[dict], temperature: float = 0.3, max_tokens: int = 1024) -> str:
    """Вызов GigaChat через общий клиент (токен кешируется между вызовами)."""
    global _default_client
    if _default_client is None:
        _default_client = GigaChatClient()
    return _default_client.chat(messages, temperature=temperature, max_tokens=max_tokens)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        answer = GigaChatClient().chat(
            [{"role": "user", "content": "Ответь одним предложением: какие виды слонов самые распространенные?"}],
            max_tokens=100,
        )
        print("Подключение к GigaChat-2-Max успешно.")
        print("Ответ модели:", answer)
    except Exception as e:
        print(f"Ошибка подключения к GigaChat: {e}")
        raise SystemExit(1)
