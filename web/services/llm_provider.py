"""Provedor do modelo de linguagem usado pelos agentes LLM.

Os agentes só precisam de uma coisa: mandar um texto e receber um JSON que siga um esquema.
Este módulo faz isso com qualquer provedor, escolhido no .env:

- `gemini`    (padrão) Google Gemini, pela API compatível com a OpenAI. Chave gratuita no Google AI Studio.
- `openai`    OpenAI (GPT) ou qualquer serviço compatível (Groq, OpenRouter, Ollama local): defina
              LLM_BASE_URL e LLM_MODEL.
- `anthropic` Claude, pelo SDK da Anthropic.

Nem todo provedor respeita o esquema do JSON do mesmo jeito. Por isso, no modo compatível com a OpenAI,
pedimos primeiro a saída com `json_schema`; se o provedor recusar o formato ou a resposta não seguir o
esquema, tentamos de novo com o esquema descrito no prompt (`json_object`). A resposta é sempre conferida
aqui contra o esquema antes de chegar ao agente.
"""
import json

PROVIDERS = {
    "gemini": {
        "label": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "model": "gemini-flash-latest",
    },
    "openai": {"label": "OpenAI (compatível)", "base_url": None, "model": ""},
    "anthropic": {"label": "Anthropic Claude", "base_url": None, "model": "claude-opus-5-5"},
}
DEFAULT_PROVIDER = "gemini"
NOT_CONFIGURED = "Agente LLM desativado: defina LLM_API_KEY no .env (veja o README) e reinicie os containers."


class LLMError(RuntimeError):
    pass


class LLMRefused(LLMError):
    pass


def settings(config):
    """Provedor, chave, endereço e modelo efetivos (com os padrões de cada provedor)."""
    provider = (config.get("LLM_PROVIDER") or DEFAULT_PROVIDER).strip().lower()
    if provider not in PROVIDERS:
        raise LLMError(f"LLM_PROVIDER desconhecido: {provider!r}. Use: {', '.join(PROVIDERS)}.")
    preset = PROVIDERS[provider]
    api_key = config.get("LLM_API_KEY") or ""
    if not api_key and provider == "anthropic":
        api_key = config.get("ANTHROPIC_API_KEY") or ""  # compatibilidade com o .env antigo
    return {
        "provider": provider,
        "label": preset["label"],
        "api_key": api_key.strip(),
        "base_url": (config.get("LLM_BASE_URL") or preset["base_url"] or None),
        "model": (config.get("LLM_MODEL") or preset["model"]).strip(),
    }


def is_configured(config):
    try:
        return bool(settings(config)["api_key"])
    except LLMError:
        return False


def describe(config):
    """Para a interface: qual provedor e modelo o agente usa."""
    try:
        s = settings(config)
    except LLMError as exc:
        return {"provider": None, "label": str(exc), "model": None}
    return {"provider": s["provider"], "label": s["label"], "model": s["model"]}


# ---------------------------------------------------------------------------
# Conferência do JSON contra o esquema (subconjunto usado pelos agentes)
# ---------------------------------------------------------------------------
def conforms(value, schema):
    kind = schema.get("type")
    if kind == "object":
        if not isinstance(value, dict):
            return False
        props = schema.get("properties", {})
        if any(k not in value for k in schema.get("required", [])):
            return False
        return all(conforms(value[k], sub) for k, sub in props.items() if k in value)
    if kind == "array":
        return isinstance(value, list) and all(conforms(v, schema.get("items", {})) for v in value)
    if kind == "string":
        return isinstance(value, str) and ("enum" not in schema or value in schema["enum"])
    return True


def _parse(raw, schema):
    text = (raw or "").strip()
    if text.startswith("```"):  # alguns modelos embrulham o JSON em bloco de código
        text = text.strip("`")
        text = text[text.find("{"):] if "{" in text else text
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    return data if conforms(data, schema) else None


# ---------------------------------------------------------------------------
# Chamada
# ---------------------------------------------------------------------------
def complete_json(config, system, prompt, schema, schema_name, client=None):
    """Envia o prompt e devolve {"data", "model", "usage", "request_id"} com `data` conforme o esquema."""
    s = settings(config)
    if not s["api_key"] and client is None:
        raise LLMError(NOT_CONFIGURED)
    if not s["model"]:
        raise LLMError("Defina LLM_MODEL no .env para o provedor escolhido.")
    if s["provider"] == "anthropic":
        return _anthropic(config, s, system, prompt, schema, client)
    return _openai_compatible(s, system, prompt, schema, schema_name, client)


def _openai_compatible(s, system, prompt, schema, schema_name, client):
    import openai

    client = client or openai.OpenAI(api_key=s["api_key"], base_url=s["base_url"], timeout=180, max_retries=2)
    schema_text = json.dumps(schema, ensure_ascii=False)
    attempts = [
        ({"type": "json_schema", "json_schema": {"name": schema_name, "schema": schema, "strict": True}}, system),
        ({"type": "json_object"},
         f"{system}\n\nResponda SOMENTE com um objeto JSON válido, sem texto antes ou depois, "
         f"seguindo exatamente este JSON Schema:\n{schema_text}"),
    ]
    last_problem = "resposta fora do formato esperado"
    for response_format, system_text in attempts:
        try:
            response = client.chat.completions.create(
                model=s["model"],
                messages=[{"role": "system", "content": system_text}, {"role": "user", "content": prompt}],
                response_format=response_format,
            )
        except openai.AuthenticationError as exc:
            raise LLMError(f"Chave da API {s['label']} inválida (LLM_API_KEY).") from exc
        except openai.PermissionDeniedError as exc:
            raise LLMError(f"A chave não tem acesso ao modelo {s['model']} ({s['label']}).") from exc
        except openai.RateLimitError as exc:
            raise LLMError(f"Limite de requisições do {s['label']} atingido (plano gratuito tem cota por minuto "
                           "e por dia); tente de novo em instantes.") from exc
        except openai.NotFoundError as exc:
            raise LLMError(f"Modelo {s['model']!r} não encontrado no {s['label']}; confira LLM_MODEL.") from exc
        except openai.BadRequestError as exc:
            # Provedor sem suporte a json_schema: tenta o modo json_object
            last_problem = f"requisição recusada ({exc.status_code})"
            continue
        except openai.APIStatusError as exc:
            raise LLMError(f"Erro da API {s['label']} ({exc.status_code}).") from exc
        except openai.APIConnectionError as exc:
            raise LLMError(f"Não foi possível conectar à API {s['label']}.") from exc

        choice = response.choices[0]
        if choice.finish_reason == "content_filter":
            raise LLMRefused("O modelo recusou processar este conteúdo.")
        if choice.finish_reason == "length":
            raise LLMError("A resposta do modelo foi truncada; reduza o texto ou o número de candidatos.")
        data = _parse(choice.message.content, schema)
        if data is not None:
            usage = getattr(response, "usage", None)
            return {
                "data": data,
                "model": getattr(response, "model", None) or s["model"],
                "request_id": getattr(response, "id", None),
                "usage": {"input_tokens": getattr(usage, "prompt_tokens", None),
                          "output_tokens": getattr(usage, "completion_tokens", None)},
            }
        last_problem = "resposta fora do formato esperado"
    raise LLMError(f"O modelo {s['model']} não devolveu um JSON válido ({last_problem}).")


def _anthropic(config, s, system, prompt, schema, client):
    import anthropic

    client = client or anthropic.Anthropic(api_key=s["api_key"])
    try:
        response = client.beta.messages.create(
            model=s["model"],
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={
                "effort": config.get("LLM_EFFORT", "high"),
                "format": {"type": "json_schema", "schema": schema},
            },
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.AuthenticationError as exc:
        raise LLMError("Chave da API Anthropic inválida.") from exc
    except anthropic.RateLimitError as exc:
        raise LLMError("Limite de requisições da API atingido; tente novamente em instantes.") from exc
    except anthropic.APIStatusError as exc:
        raise LLMError(f"Erro da API Anthropic ({exc.status_code}): {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise LLMError("Não foi possível conectar à API Anthropic.") from exc

    if response.stop_reason == "refusal":
        raise LLMRefused("O modelo recusou processar este conteúdo.")
    if response.stop_reason == "max_tokens":
        raise LLMError("A resposta do modelo foi truncada; reduza o texto ou o número de candidatos.")
    raw = next((b.text for b in response.content if b.type == "text"), "")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LLMError("Resposta do modelo não é um JSON válido.") from exc
    usage = getattr(response, "usage", None)
    return {
        "data": data,
        "model": getattr(response, "model", s["model"]),
        "request_id": getattr(response, "_request_id", None),
        "usage": {"input_tokens": getattr(usage, "input_tokens", None),
                  "output_tokens": getattr(usage, "output_tokens", None)},
    }
