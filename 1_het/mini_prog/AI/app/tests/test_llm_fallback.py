import httpx
import pytest

from app.services import ollama_call


def failing_cloud(calls):
    async def generate(base_url, model, headers, prompt, json_mode, timeout, options=None):
        calls.append(base_url)
        if "ollama.com" in base_url:
            raise httpx.ConnectError("getaddrinfo failed")
        return ollama_call.LlmResult(text="local answer")
    return generate


@pytest.mark.asyncio
async def test_cloud_failure_falls_back_to_local_model_by_default(monkeypatch):
    calls = []
    monkeypatch.setattr(ollama_call, "LLM_PROVIDER", "ollama")
    monkeypatch.setattr(ollama_call, "OLLAMA_API_KEY", "key")
    monkeypatch.setattr(ollama_call, "OLLAMA_BASE_URL", "https://ollama.com/api")
    monkeypatch.setattr(ollama_call, "LLM_LOCAL_FALLBACK", True)
    monkeypatch.setattr(ollama_call, "_generate", failing_cloud(calls))

    result = await ollama_call._call("q", False, 5, None, None, None)

    assert result.text == "local answer"
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_cloud_failure_raises_when_local_fallback_is_disabled(monkeypatch):
    calls = []
    monkeypatch.setattr(ollama_call, "LLM_PROVIDER", "ollama")
    monkeypatch.setattr(ollama_call, "OLLAMA_API_KEY", "key")
    monkeypatch.setattr(ollama_call, "OLLAMA_BASE_URL", "https://ollama.com/api")
    monkeypatch.setattr(ollama_call, "LLM_LOCAL_FALLBACK", False)
    monkeypatch.setattr(ollama_call, "_generate", failing_cloud(calls))

    with pytest.raises(httpx.ConnectError):
        await ollama_call._call("q", False, 5, None, None, None)
    assert len(calls) == 1


class FakeResponse:
    def __init__(self, status_code, data=None):
        self.status_code = status_code
        self._data = data or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            request = httpx.Request("POST", "http://x")
            raise httpx.HTTPStatusError("err", request=request, response=httpx.Response(self.status_code, request=request))

    def json(self):
        return self._data


def fake_client(responses, sent):
    class Client:
        def __init__(self, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers, json):
            sent.append({"url": url, "headers": headers, "body": dict(json)})
            return responses.pop(0)
    return Client


CHAT_OK = {"choices": [{"message": {"content": "bme answer"}}], "usage": {"prompt_tokens": 7, "completion_tokens": 3}}


@pytest.mark.asyncio
async def test_openai_provider_posts_chat_completions(monkeypatch):
    sent = []
    monkeypatch.setattr(ollama_call, "LLM_PROVIDER", "openai")
    monkeypatch.setattr(ollama_call, "OPENAI_BASE_URL", "http://bme:4000/v1")
    monkeypatch.setattr(ollama_call, "OPENAI_API_KEY", "token")
    monkeypatch.setattr(ollama_call, "OPENAI_MODEL", "aut-llm")
    monkeypatch.setattr(ollama_call.httpx, "AsyncClient", fake_client([FakeResponse(200, CHAT_OK)], sent))

    result = await ollama_call._call("q", True, 5, None, None, {"temperature": 0, "num_predict": 50})

    assert result.text == "bme answer"
    assert (result.input_tokens, result.output_tokens) == (7, 3)
    assert sent[0]["url"] == "http://bme:4000/v1/chat/completions"
    assert sent[0]["headers"] == {"Authorization": "Bearer token"}
    assert sent[0]["body"]["model"] == "aut-llm"
    assert sent[0]["body"]["messages"] == [{"role": "user", "content": "q"}]
    assert sent[0]["body"]["response_format"] == {"type": "json_object"}
    assert sent[0]["body"]["max_tokens"] == 50


@pytest.mark.asyncio
async def test_openai_json_mode_retries_without_response_format(monkeypatch):
    sent = []
    responses = [FakeResponse(400), FakeResponse(200, CHAT_OK)]
    monkeypatch.setattr(ollama_call.httpx, "AsyncClient", fake_client(responses, sent))

    result = await ollama_call._chat_completions("http://bme:4000/v1", "aut-llm", {}, "q", True, 5)

    assert result.text == "bme answer"
    assert "response_format" in sent[0]["body"]
    assert "response_format" not in sent[1]["body"]


@pytest.mark.asyncio
async def test_openai_failure_falls_back_to_local_model(monkeypatch):
    calls = []

    async def failing_chat(*args, **kwargs):
        raise httpx.ConnectError("no vpn")

    monkeypatch.setattr(ollama_call, "LLM_PROVIDER", "openai")
    monkeypatch.setattr(ollama_call, "LLM_LOCAL_FALLBACK", True)
    monkeypatch.setattr(ollama_call, "_chat_completions", failing_chat)
    monkeypatch.setattr(ollama_call, "_generate", failing_cloud(calls))

    result = await ollama_call._call("q", False, 5, None, None, None)

    assert result.text == "local answer"
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_v1_base_url_uses_chat_completions(monkeypatch):
    sent = []
    monkeypatch.setattr(ollama_call, "LLM_PROVIDER", "ollama")
    monkeypatch.setattr(ollama_call.httpx, "AsyncClient", fake_client([FakeResponse(200, CHAT_OK)], sent))

    result = await ollama_call._call("q", False, 5, "judge-model", "http://bme:4000/v1/", None)

    assert result.text == "bme answer"
    assert sent[0]["url"] == "http://bme:4000/v1/chat/completions"
    assert sent[0]["body"]["model"] == "judge-model"
