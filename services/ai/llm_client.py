import os
from urllib.parse import urlsplit

from openai import OpenAI


class LLMConfigurationError(ValueError):
    pass


class InvalidModelResponse(ValueError):
    pass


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
            timeout=20.0,
            max_retries=0,
            _strict_response_validation=True,
        )

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        completion = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': user_prompt},
            ],
            response_format={'type': 'json_object'},
        )

        if not completion.choices:
            raise InvalidModelResponse('Missing choices')
        choice = completion.choices[0]
        if choice.finish_reason != 'stop' or not choice.message.content:
            raise InvalidModelResponse('Incomplete model response')
        return choice.message.content
