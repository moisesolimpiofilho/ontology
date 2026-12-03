"""Barramento de eventos da governança (mensageria com Redis Streams).

Padrão outbox transacional:
1. `emit(cur, ...)` grava o evento em `domain_events` NA MESMA transação da mudança de estado
   (se a transação falhar, o evento não existe; se der certo, ele não se perde);
2. `relay_pending()` publica no Redis Stream os eventos ainda não publicados. É chamado logo
   após cada commit pela API e periodicamente pelo serviço de agentes (reenvio se o Redis caiu);
3. Os agentes LLM leem o stream com consumer groups (cada agente recebe todos os eventos,
   processa os que lhe interessam e confirma com XACK).
"""
import json
import logging

import redis
from flask import current_app

from services import db
from services.db import Json

STREAM = "ontocube:eventos"
STREAM_MAXLEN = 10000
log = logging.getLogger("ontocube.events")

# Nomes dos eventos emitidos a cada ação do fluxo
PROPOSAL_EVENTS = {
    "criada": "proposta.criada",
    "iniciar_analise": "proposta.analise_iniciada",
    "salvar_copia": "proposta.copia_salva",
    "correcao_validador": "proposta.triplas_corrigidas",
    "submeter": "proposta.verificada",
    "reverificacao": "proposta.verificada",
    "solicitar_ajustes": "proposta.ajustes_solicitados",
    "aprovar": "proposta.aprovada",
    "rejeitar": "proposta.rejeitada",
    "rebase": "proposta.base_reaberta",
    "publicar": "proposta.publicada",
    "preparacao_pronta": "publicacao.preparada",
    "preparacao_falhou": "publicacao.preparacao_falhou",
    "reprocessar_preparacao": "proposta.aprovada",
}

_client = None


def client():
    global _client
    if _client is None:
        _client = redis.Redis.from_url(current_app.config["REDIS_URL"], decode_responses=True,
                                       socket_connect_timeout=3, socket_timeout=10)
    return _client


def emit(cur, event_type, aggregate, payload=None, actor_id=None):
    """Grava o evento no outbox (dentro da transação do chamador)."""
    cur.execute(
        "INSERT INTO domain_events (type, aggregate, payload, actor_id) VALUES (%s, %s, %s, %s) RETURNING id",
        (event_type, aggregate, Json(payload or {}), actor_id),
    )
    return cur.fetchone()["id"]


def relay_pending(limit=200):
    """Publica no Redis Stream os eventos do outbox ainda não publicados. Retorna quantos publicou.

    As linhas ficam travadas (FOR UPDATE SKIP LOCKED) durante o envio: se a API e o serviço de
    agentes rodarem o relay ao mesmo tempo, cada evento é publicado por um só deles.
    """
    published = 0
    with db.transaction() as cur:
        cur.execute(
            "SELECT id, type, aggregate, payload, actor_id, created_at FROM domain_events "
            "WHERE published_at IS NULL ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED", (limit,))
        rows = cur.fetchall()
        for row in rows:
            try:
                stream_id = client().xadd(STREAM, {
                    "event_id": str(row["id"]),
                    "type": row["type"],
                    "aggregate": row["aggregate"],
                    "actor_id": str(row["actor_id"] or ""),
                    "created_at": row["created_at"].isoformat(),
                    "payload": json.dumps(row["payload"], ensure_ascii=False),
                }, maxlen=STREAM_MAXLEN, approximate=True)
            except redis.RedisError as exc:
                log.warning("Redis indisponível; %d evento(s) ficam no outbox para reenvio: %s",
                            len(rows) - published, exc)
                break
            cur.execute("UPDATE domain_events SET published_at = now(), stream_id = %s WHERE id = %s",
                        (stream_id, row["id"]))
            published += 1
    return published


def try_relay():
    """Chamado pela API após o commit: falhas não afetam a requisição (o relay dos agentes reenvia)."""
    try:
        relay_pending()
    except Exception:
        current_app.logger.exception("Falha ao publicar eventos no Redis (ficam no outbox)")


# ---------------------------------------------------------------------------
# Consumo (agentes)
# ---------------------------------------------------------------------------
def ensure_group(group):
    try:
        client().xgroup_create(STREAM, group, id="0", mkstream=True)
    except redis.ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


def read(group, consumer, block_ms=5000, count=10, pending=False):
    """Lê eventos do grupo. pending=True relê os que este consumidor recebeu e não confirmou (após queda)."""
    resp = client().xreadgroup(group, consumer, {STREAM: "0" if pending else ">"}, count=count, block=None if pending else block_ms)
    out = []
    for _stream, entries in resp or []:
        for msg_id, fields in entries:
            if not fields:  # entrada já removida do stream
                continue
            out.append((msg_id, {**fields, "payload": json.loads(fields.get("payload") or "{}")}))
    return out


def ack(group, msg_id):
    client().xack(STREAM, group, msg_id)


def bus_status():
    """Situação da mensageria para o painel: tamanho do stream, grupos (agentes) e pendências."""
    info = {"stream": STREAM, "online": False, "length": None, "groups": []}
    try:
        info["length"] = client().xlen(STREAM)
        info["groups"] = [
            {"name": g["name"], "consumers": g["consumers"], "pending": g["pending"],
             "lag": g.get("lag"), "last_delivered": g.get("last-delivered-id")}
            for g in client().xinfo_groups(STREAM)
        ]
        info["online"] = True
    except redis.ResponseError:
        info["online"] = True  # stream ainda não criado
        info["length"] = 0
    except redis.RedisError as exc:
        info["error"] = str(exc)
    info["outbox_pending"] = db.fetch_one("SELECT count(*) AS n FROM domain_events WHERE published_at IS NULL")["n"]
    return info


def recent_events(limit=100, aggregate=None):
    params, where = [], ""
    if aggregate:
        where, params = "WHERE e.aggregate = %s", [aggregate]
    return db.fetch_all(
        "SELECT e.id, e.type, e.aggregate, e.payload, e.created_at, e.published_at, e.stream_id, "
        "u.display_name AS actor, u.role AS actor_role FROM domain_events e LEFT JOIN users u ON u.id = e.actor_id "
        f"{where} ORDER BY e.id DESC LIMIT %s", (*params, limit))
