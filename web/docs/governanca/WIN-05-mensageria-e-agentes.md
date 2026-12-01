# WIN-05 — Mensageria e agentes LLM

**Usado em:** SOP-02, SOP-03, SOP-04.

A governança é orientada a eventos: os atores humanos agem pelo painel e os **atores automatizados (agentes LLM)** reagem aos eventos publicados na mensageria.

## Como um evento nasce e chega ao agente

1. Uma ação (ex.: **Aprovar**) altera o estado da proposta e grava o evento em `domain_events` **na mesma transação** (padrão *outbox*). Se a transação falhar, o evento não existe; se der certo, ele não se perde.
2. Logo após o commit, a API publica o evento no **Redis Stream** `ontocube:eventos`. Se o Redis estiver fora do ar, o evento fica no outbox e o serviço `agentes` reenvia quando ele voltar.
3. Cada agente é um **consumer group** do stream: recebe todos os eventos, processa os que lhe interessam e confirma (`XACK`). Se o serviço cair no meio, ao voltar ele relê o que recebeu e não confirmou.
4. O trabalho do agente é registrado em `agent_jobs` (na fila → processando → concluído/erro) e o resultado volta para a proposta, gerando novos eventos.

## Eventos principais

| Evento | Quem emite | Quem consome |
|---|---|---|
| `proposta.criada`, `proposta.analise_iniciada`, `proposta.copia_salva`, `proposta.verificada` | API (ações humanas) | — (auditoria) |
| `proposta.aprovada` | Engenheiro ao aprovar | **agente-publicacao** |
| `publicacao.preparada` / `publicacao.preparacao_falhou` | agente-publicacao | — (painel) |
| `proposta.publicada`, `proposta.rejeitada`, `proposta.ajustes_solicitados` | API | — (auditoria) |
| `agente.ingestao_solicitada` | Engenheiro ao disparar a ingestão | **agente-ontology-learning** |
| `agente.candidatos_gerados` / `agente.ingestao_falhou` | agente-ontology-learning | — (painel) |

## Acompanhar

- Painel: **🏛️ Governança → 📡 Eventos e agentes** (situação do stream, agentes, pendências, trabalhos e eventos).
- Terminal:

```bash
docker logs -f agentes_llm                                   # o que os agentes estão fazendo
docker exec redis_ontocube redis-cli XLEN ontocube:eventos   # mensagens no stream
docker exec redis_ontocube redis-cli XINFO GROUPS ontocube:eventos
```

- Após alterar o código dos agentes: `docker compose restart agentes` (o serviço não tem hot reload).
