"""Camada de provedor do LLM (services/llm_provider.py) no modo compatível com a OpenAI (Gemini, GPT...),
com um cliente simulado: nada sai para a rede."""
import json
from types import SimpleNamespace

import openai
import pytest

from services import llm_agent, llm_provider

SCHEMA = {
    "type": "object",
    "properties": {
        "itens": {"type": "array", "items": {"type": "object", "properties": {
            "nome": {"type": "string"}, "tipo": {"type": "string", "enum": ["classe", "propriedade"]}},
            "required": ["nome", "tipo"]}},
    },
    "required": ["itens"],
}
OK = {"itens": [{"nome": "Doca", "tipo": "classe"}]}
GEMINI = {"LLM_PROVIDER": "gemini", "LLM_API_KEY": "chave-teste", "LLM_MODEL": "", "LLM_BASE_URL": ""}


def reply(content, finish="stop"):
    return SimpleNamespace(
        choices=[SimpleNamespace(finish_reason=finish, message=SimpleNamespace(content=content))],
        model="gemini-flash-latest", id="req-1",
        usage=SimpleNamespace(prompt_tokens=11, completion_tokens=7))


def api_error(cls, status):
    """Exceção do SDK da OpenAI sem montar uma resposta HTTP de verdade."""
    exc = cls.__new__(cls)
    Exception.__init__(exc, f"erro {status}")
    exc.status_code = status
    return exc


def bad_request():
    return api_error(openai.BadRequestError, 400)


class FakeOpenAI:
    """Devolve as respostas na ordem; uma exceção na lista é levantada."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_gemini_is_the_default_with_its_endpoint_and_model():
    s = llm_provider.settings({"LLM_API_KEY": "x"})
    assert s["provider"] == "gemini"
    assert s["base_url"] == "https://generativelanguage.googleapis.com/v1beta/openai/"
    assert s["model"] == "gemini-flash-latest"
    assert llm_provider.describe({"LLM_API_KEY": "x"}) == {
        "provider": "gemini", "label": "Google Gemini", "model": "gemini-flash-latest"}


def test_model_and_base_url_can_be_overridden():
    s = llm_provider.settings({"LLM_PROVIDER": "openai", "LLM_API_KEY": "x",
                               "LLM_BASE_URL": "https://api.groq.com/openai/v1", "LLM_MODEL": "llama-x"})
    assert (s["base_url"], s["model"]) == ("https://api.groq.com/openai/v1", "llama-x")


def test_old_anthropic_key_still_works_only_for_anthropic():
    assert llm_provider.is_configured({"LLM_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "sk"})
    assert not llm_provider.is_configured({"LLM_PROVIDER": "gemini", "ANTHROPIC_API_KEY": "sk"})


def test_unknown_provider_is_not_configured():
    assert not llm_provider.is_configured({"LLM_PROVIDER": "xyz", "LLM_API_KEY": "x"})
    assert llm_provider.describe({"LLM_PROVIDER": "xyz"})["provider"] is None


def test_without_key_raises_not_configured():
    with pytest.raises(llm_provider.LLMError, match="LLM_API_KEY"):
        llm_provider.complete_json({"LLM_PROVIDER": "gemini"}, "s", "p", SCHEMA, "t")


def test_openai_without_model_asks_for_llm_model():
    with pytest.raises(llm_provider.LLMError, match="LLM_MODEL"):
        llm_provider.complete_json({"LLM_PROVIDER": "openai", "LLM_API_KEY": "x"}, "s", "p", SCHEMA, "t")


def test_json_schema_answer_is_returned_with_usage():
    client = FakeOpenAI(reply(json.dumps(OK)))
    out = llm_provider.complete_json(GEMINI, "sistema", "texto", SCHEMA, "itens", client=client)
    assert out["data"] == OK
    assert out["usage"] == {"input_tokens": 11, "output_tokens": 7}
    assert out["request_id"] == "req-1"
    call = client.calls[0]
    assert call["model"] == "gemini-flash-latest"
    assert call["response_format"]["type"] == "json_schema"
    assert call["response_format"]["json_schema"]["schema"] == SCHEMA


def test_falls_back_to_json_object_when_schema_mode_is_rejected():
    client = FakeOpenAI(bad_request(), reply("```json\n" + json.dumps(OK) + "\n```"))
    out = llm_provider.complete_json(GEMINI, "sistema", "texto", SCHEMA, "itens", client=client)
    assert out["data"] == OK
    second = client.calls[1]
    assert second["response_format"] == {"type": "json_object"}
    assert '"enum"' in second["messages"][0]["content"]  # o esquema vai no prompt


def test_falls_back_when_answer_does_not_follow_the_schema():
    wrong = {"itens": [{"nome": "Doca", "tipo": "outro"}]}  # fora do enum
    client = FakeOpenAI(reply(json.dumps(wrong)), reply(json.dumps(OK)))
    assert llm_provider.complete_json(GEMINI, "s", "p", SCHEMA, "itens", client=client)["data"] == OK


def test_gives_up_after_two_invalid_answers():
    client = FakeOpenAI(reply("não é json"), reply("{}"))
    with pytest.raises(llm_provider.LLMError, match="JSON válido"):
        llm_provider.complete_json(GEMINI, "s", "p", SCHEMA, "itens", client=client)


def test_truncated_and_filtered_answers():
    with pytest.raises(llm_provider.LLMError, match="truncada"):
        llm_provider.complete_json(GEMINI, "s", "p", SCHEMA, "itens", client=FakeOpenAI(reply("{", "length")))
    with pytest.raises(llm_provider.LLMRefused):
        llm_provider.complete_json(GEMINI, "s", "p", SCHEMA, "itens",
                                   client=FakeOpenAI(reply("", "content_filter")))


def test_rate_limit_mentions_free_tier_quota():
    client = FakeOpenAI(api_error(openai.RateLimitError, 429))
    with pytest.raises(llm_provider.LLMError, match="plano gratuito"):
        llm_provider.complete_json(GEMINI, "s", "p", SCHEMA, "itens", client=client)


def test_conforms():
    assert llm_provider.conforms(OK, SCHEMA)
    assert not llm_provider.conforms({}, SCHEMA)
    assert not llm_provider.conforms({"itens": "x"}, SCHEMA)


def test_agent_release_notes_through_gemini():
    """O agente de publicação funciona igual com o Gemini (mesmo prompt, mesmo esquema)."""
    from test_agent_and_fair import NOTES, ONTO
    client = FakeOpenAI(reply(json.dumps(NOTES)))
    proposal = {"id": 7, "title": "Incluir Professor", "description": "d", "justification": "j"}
    diff = {"impact": "patch", "concepts": []}
    out = llm_agent.generate_release_notes({**GEMINI, "LLM_MAX_INPUT_CHARS": 1000}, ONTO, proposal, diff,
                                           "1.0.0", "1.0.1", client=client)
    assert out["notes"] == NOTES
    assert out["usage"] == {"input_tokens": 11, "output_tokens": 7}
    call = client.calls[0]
    assert call["model"] == "gemini-flash-latest"
    assert call["response_format"]["json_schema"]["schema"] == llm_agent.RELEASE_NOTES_SCHEMA
    assert "1.0.0 → nova versão: 1.0.1" in call["messages"][1]["content"]
