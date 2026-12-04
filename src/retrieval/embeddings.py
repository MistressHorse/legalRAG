uri = "emb://b1g64k38dmitq1pc8ahr/text-embeddings-v2-doc/latest"
"""
src/retrieval/embeddings.py

Модуль для преобразования текстов в векторные представления через Yandex AI Studio API.
Использует облачный сервис Yandex Text Embeddings v2.
"""

import os
from typing import List
import requests
from dotenv import load_dotenv
from langchain_core.embeddings import Embeddings


# Загружаем переменные окружения из .env
load_dotenv()


class YandexEmbeddings(Embeddings):
    """
    Класс для работы с Yandex Text Embeddings v2 через REST API.

    Использует две модели:
    - text-embeddings-v2-doc: для индексации документов (судебная база)
    - text-embeddings-v2-query: для поисковых запросов и пользовательских чанков

    Наследуется от langchain_core.embeddings.Embeddings для совместимости с LangChain и Chroma.
    """

    # URI моделей Yandex Text Embeddings v2
    DOC_MODEL_URI = "emb://b1g64k38dmitq1pc8ahr/text-embeddings-v2-doc/latest"
    QUERY_MODEL_URI = "emb://b1g64k38dmitq1pc8ahr/text-embeddings-v2-query/latest"

    # REST API endpoint
    API_URL = "https://ai.api.cloud.yandex.net/foundationModels/v1/textEmbedding"

    # Ожидаемая размерность векторов
    EMBEDDING_DIM = 256

    # Тайм-аут HTTP-запросов в секундах
    TIMEOUT = 30

    def __init__(self):
        """
        Инициализация клиента эмбеддингов.

        Получает API-ключ и идентификатор каталога из переменных окружения.

        Raises:
            ValueError: Если не указаны необходимые переменные окружения.
        """
        self.api_key = os.getenv("YANDEX_API_KEY")
        self.folder_id = os.getenv("YANDEX_FOLDER_ID")

        if not self.api_key:
            raise ValueError(
                "Не указан YANDEX_API_KEY в переменных окружения. "
                "Добавьте его в файл .env"
            )

        if not self.folder_id:
            raise ValueError(
                "Не указан YANDEX_FOLDER_ID в переменных окружения. "
                "Добавьте его в файл .env"
            )

    def _request_embedding(self, text: str, model_uri: str) -> List[float]:
        """
        Внутренний метод для выполнения одного запроса к Yandex API.

        Args:
            text (str): Текст для векторизации.
            model_uri (str): URI модели (doc или query).

        Returns:
            List[float]: Векторное представление текста.

        Raises:
            ValueError: Если текст пустой или API вернул некорректный ответ.
            requests.exceptions.RequestException: При ошибках HTTP-запроса.
        """
        # Проверка входных данных
        if not text or not text.strip():
            raise ValueError("Текст не может быть пустым")

        # Формируем заголовки запроса
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
            "x-folder-id": self.folder_id
        }

        # Формируем тело запроса
        payload = {
            "modelUri": model_uri,
            "text": text
        }

        try:
            # Выполняем POST-запрос к API
            response = requests.post(
                self.API_URL,
                headers=headers,
                json=payload,
                timeout=self.TIMEOUT
            )

            # Проверяем статус ответа
            if response.status_code == 401:
                raise ValueError(
                    "Ошибка авторизации. Проверьте YANDEX_API_KEY в .env"
                )
            elif response.status_code == 403:
                raise ValueError(
                    "Доступ запрещён. Проверьте YANDEX_FOLDER_ID и права API-ключа"
                )
            elif response.status_code == 400:
                error_msg = response.json().get("message", "Неизвестная ошибка")
                raise ValueError(f"Некорректный запрос к API: {error_msg}")
            elif response.status_code != 200:
                raise ValueError(
                    f"API вернул ошибку со статусом {response.status_code}: "
                    f"{response.text}"
                )

            # Парсим JSON-ответ
            try:
                result = response.json()
            except requests.exceptions.JSONDecodeError:
                raise ValueError("API вернул некорректный JSON")

            # Извлекаем вектор из ответа
            if "embedding" not in result:
                raise ValueError(
                    f"В ответе API отсутствует поле 'embedding'. "
                    f"Получен ответ: {result}"
                )

            embedding = result["embedding"]

            # Проверяем корректность вектора
            if not isinstance(embedding, list) or len(embedding) == 0:
                raise ValueError("Получен некорректный вектор от API")

            # Проверяем размерность
            if len(embedding) != self.EMBEDDING_DIM:
                raise ValueError(
                    f"Неожиданная размерность вектора: {len(embedding)}. "
                    f"Ожидалось: {self.EMBEDDING_DIM}"
                )

            # Проверяем, что все значения числовые
            if not all(isinstance(x, (int, float)) for x in embedding):
                raise ValueError("Вектор содержит нечисловые значения")

            return embedding

        except requests.exceptions.Timeout:
            raise ValueError(
                f"Превышен тайм-аут запроса к API ({self.TIMEOUT} сек)"
            )
        except requests.exceptions.ConnectionError:
            raise ValueError(
                "Не удалось подключиться к Yandex API. Проверьте интернет-соединение"
            )
        except requests.exceptions.RequestException as e:
            raise ValueError(f"Ошибка HTTP-запроса: {e}")

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        """
        Преобразует список текстов в векторы для индексации документов.

        Использует модель text-embeddings-v2-doc.

        Args:
            texts (List[str]): Список текстов для векторизации.

        Returns:
            List[List[float]]: Список векторов в том же порядке, что и входные тексты.
        """
        # Обработка пустого списка
        if not texts:
            return []

        embeddings = []

        # Последовательно обрабатываем каждый текст
        for text in texts:
            embedding = self._request_embedding(text, self.DOC_MODEL_URI)
            embeddings.append(embedding)

        return embeddings

    def embed_query(self, text: str) -> List[float]:
        """
        Преобразует один поисковый запрос в вектор.

        Использует модель text-embeddings-v2-query.

        Args:
            text (str): Поисковый запрос.

        Returns:
            List[float]: Векторное представление запроса.

        Raises:
            ValueError: Если текст пустой.
        """
        if not text or not text.strip():
            raise ValueError("Поисковый запрос не может быть пустым")

        return self._request_embedding(text, self.QUERY_MODEL_URI)

    def embed_queries(self, texts: List[str]) -> List[List[float]]:
        """
        Преобразует список пользовательских чанков в поисковые векторы.

        Использует модель text-embeddings-v2-query.
        Применяется для пользовательских документов, которые используются
        как запросы к судебной базе.

        Args:
            texts (List[str]): Список пользовательских чанков.

        Returns:
            List[List[float]]: Список поисковых векторов в том же порядке.
        """
        # Обработка пустого списка
        if not texts:
            return []

        embeddings = []

        # Последовательно обрабатываем каждый текст
        for text in texts:
            embedding = self._request_embedding(text, self.QUERY_MODEL_URI)
            embeddings.append(embedding)

        return embeddings


# Пример использования (для тестирования)
if __name__ == "__main__":
    # Создаём объект эмбеддингов
    embeddings = YandexEmbeddings()

    # Пример 1: Векторизация судебных документов
    court_documents = [
        "Решение арбитражного суда по делу о взыскании задолженности...",
        "Постановление апелляционной инстанции о расторжении договора поставки...",
        "Определение о принятии искового заявления к рассмотрению..."
    ]

    print("Векторизация судебных документов:")
    doc_embeddings = embeddings.embed_documents(court_documents)
    print(f"Получено {len(doc_embeddings)} векторов")
    print(f"Размерность первого вектора: {len(doc_embeddings[0])}")

    # Пример 2: Векторизация поискового запроса
    search_query = "Взыскание задолженности по договору поставки"

    print("\nВекторизация поискового запроса:")
    query_embedding = embeddings.embed_query(search_query)
    print(f"Размерность вектора: {len(query_embedding)}")

    # Пример 3: Векторизация пользовательских чанков
    user_chunks = [
        "Договор оказания услуг между ИП Ивановым и ООО Маркетплейс...",
        "Претензия о нарушении условий сотрудничества...",
        "Переписка с технической поддержкой площадки..."
    ]

    print("\nВекторизация пользовательских чанков:")
    user_embeddings = embeddings.embed_queries(user_chunks)
    print(f"Получено {len(user_embeddings)} векторов")
    print(f"Размерность первого вектора: {len(user_embeddings[0])}")