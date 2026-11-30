import os
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import monotonic, sleep
from typing import Literal
from urllib.parse import urlsplit

from openai import APIConnectionError, APIError, APIResponseValidationError, APIStatusError, OpenAI
from pydantic import BaseModel, Field, ValidationError

ATTEMPT_TIMEOUT = 12.0
PROVIDER_BUDGET = 42.0
REQUEST_TIMEOUT = 45.0
MAX_ATTEMPTS = 3
RETRYABLE_STATUSES = {408, 429, 500, 502, 503, 504}
CORRECTION = ('Предыдущий ответ нарушил формат или ограничения задачи. '
              'Верни только корректный JSON и проверь его по схеме и переданным ограничениям.')


class LLMConfigurationError(ValueError):
    pass


class InvalidModelResponse(ValueError):
    pass


def retry_after(error):
    if not isinstance(error, APIStatusError):
        return 0.0
    header = error.response.headers.get('Retry-After', '')
    if header.isascii() and header.isdecimal() and len(header) <= 10:
        return float(header)
    try:
        date = parsedate_to_datetime(header)
        return max(0.0, (date.astimezone(UTC) - datetime.now(UTC)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return 0.0


def generate_checked(client, system_prompt, user_prompt, validate, *, budget=REQUEST_TIMEOUT):
    deadline = monotonic() + min(PROVIDER_BUDGET, budget - 1)
    correction = False
    for attempt in range(MAX_ATTEMPTS):
        prompt = f'{system_prompt}\n\n{CORRECTION}' if correction else system_prompt
        try:
            result = client.generate(system_prompt=prompt, user_prompt=user_prompt)
            return validate(result)
        except (InvalidModelResponse, APIResponseValidationError):
            if correction or attempt + 1 == MAX_ATTEMPTS or deadline - monotonic() < ATTEMPT_TIMEOUT:
                raise
            correction = True
        except APIError as error:
            status = error.status_code if isinstance(error, APIStatusError) else None
            temporary = isinstance(error, APIConnectionError) or status in RETRYABLE_STATUSES
            if (not temporary or error.code in {'insufficient_quota', 'quota_exceeded'}
                    or attempt + 1 == MAX_ATTEMPTS):
                raise
            delay = max(0.5 * 2 ** attempt, retry_after(error))
            if delay + ATTEMPT_TIMEOUT > deadline - monotonic():
                raise
            sleep(delay)


class CompletionMessage(BaseModel):
    content: str = Field(min_length=1)


class CompletionChoice(BaseModel):
    finish_reason: Literal['stop']
    message: CompletionMessage


class ProviderCompletion(BaseModel):
    choices: list[CompletionChoice] = Field(min_length=1)


class LLMClient:
    def __init__(self):
        self.model = os.getenv('LLM_MODEL', '').strip()
        base_url = os.getenv('LLM_BASE_URL', '').strip()
        api_key = os.getenv('LLM_API_KEY', '').strip()
        try:
            url = urlsplit(base_url)
            valid_url = url.scheme in {'http', 'https'} and url.hostname and not url.username and not url.password
            port = url.port
        except ValueError:
            raise LLMConfigurationError('Invalid model provider URL') from None
        if not all((self.model, api_key, valid_url)) or port == 0:
            raise LLMConfigurationError('Missing or invalid model provider configuration')

        self.client = OpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=ATTEMPT_TIMEOUT,
            max_retries=0,
            _strict_response_validation=True,
        )

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        response = self.client.chat.completions.with_raw_response.create(
            model=self.model,
            messages=[
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': user_prompt},
            ],
            response_format={'type': 'json_object'},
        )

        # Compatible providers can add transport metadata outside OpenAI's schema.
        # Validate the completion fields that feed the separate schedule validator.
        try:
            completion = ProviderCompletion.model_validate_json(response.http_response.content, strict=True)
        except ValidationError:
            raise InvalidModelResponse('Invalid chat completion') from None
        return completion.choices[0].message.content
