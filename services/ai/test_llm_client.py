import json

import httpx2
import pytest
from openai import OpenAI

from services.ai.llm_client import InvalidModelResponse, LLMClient


@pytest.fixture
def provider(monkeypatch):
    sent = []
    completion = {
        'id': 'test-chat',
        'object': 'chat.completion',
        'created': 1,
        'model': 'test-model',
        'service_tier': 'provider-specific-tier',
        'choices': [{'index': 0, 'finish_reason': 'stop',
                     'message': {'role': 'assistant', 'content': '{"items":[]}'}}],
    }

    def respond(request):
        sent.append(json.loads(request.content))
        return httpx2.Response(200, json=completion)

    with httpx2.Client(transport=httpx2.MockTransport(respond)) as http:
        monkeypatch.setenv('LLM_BASE_URL', 'https://provider.invalid/v1')
        monkeypatch.setenv('LLM_API_KEY', 'synthetic-test-only')
        monkeypatch.setenv('LLM_MODEL', 'test-model')
        monkeypatch.setattr('services.ai.llm_client.OpenAI', lambda **kwargs: OpenAI(http_client=http, **kwargs))
        yield LLMClient(), completion, sent


def test_transport_validates_completion_without_provider_specific_metadata(provider):
    client, _, sent = provider
    assert client.generate('Schedule system prompt', 'Synthetic context') == '{"items":[]}'
    assert sent[0]['response_format'] == {'type': 'json_object'}


@pytest.mark.parametrize('choices', [
    [],
    [{'finish_reason': 'length', 'message': {'content': 'truncated'}}],
    [{'finish_reason': 'stop', 'message': {'content': None}}],
    [{'finish_reason': 'stop', 'message': {'content': 42}}],
])
def test_transport_rejects_missing_incomplete_or_invalid_content(provider, choices):
    client, completion, _ = provider
    completion['choices'] = choices
    with pytest.raises(InvalidModelResponse, match='Invalid chat completion'):
        client.generate('Schedule system prompt', 'Synthetic context')
