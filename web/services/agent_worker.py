"""Serviço dos agentes LLM: consome o barramento de eventos (Redis Streams).

Uso: python -m services.agent_worker   (serviço `agentes` do docker-compose)

Atores automatizados (cada um é um consumer group: recebe todos os eventos e reage aos seus):
- agente-publicacao        -> proposta.aprovada           : prepara o pacote de publicação
- agente-ontology-learning -> agente.ingestao_solicitada  : gera candidatos e abre a proposta

Além disso, roda o relay do outbox: publica no Redis os eventos gravados no Postgres que ainda
não foram enviados (por exemplo, se o Redis estava fora quando a API gravou a transação).
"""
import logging
import signal
import threading
import time

import redis

from app import create_app
from services import events, governance

log = logging.getLogger("ontocube.agentes")
CONSUMER = "worker-1"  # nome fixo: após reinício, o consumidor relê o que recebeu e não confirmou

AGENTS = {
    "agente-publicacao": {
        "proposta.aprovada": lambda ev: governance.prepare_publication(int(ev["payload"]["job_id"])),
    },
    "agente-ontology-learning": {
        "agente.ingestao_solicitada": lambda ev: governance.process_ingestion_job(int(ev["payload"]["job_id"])),
    },
}


def _handle(group, handlers, msg_id, ev):
    handler = handlers.get(ev.get("type"))
    if handler:
        log.info("[%s] %s (%s) -> processando", group, ev["type"], ev.get("aggregate"))
        try:
            handler(ev)
            log.info("[%s] %s concluído", group, ev["type"])
        except Exception:
            # O erro fica registrado no trabalho (agent_jobs) e na proposta; confirmamos a mensagem
            # para não reprocessar em loop. O humano pode pedir nova preparação pelo painel.
            log.exception("[%s] falha ao processar %s", group, ev["type"])
    events.ack(group, msg_id)


def consume(app, group, handlers, stop):
    with app.app_context():
        while not stop.is_set():
            try:
                events.ensure_group(group)
                for msg_id, ev in events.read(group, CONSUMER, pending=True):  # pendências após queda
                    _handle(group, handlers, msg_id, ev)
                log.info("[%s] aguardando eventos em %s", group, events.STREAM)
                while not stop.is_set():
                    for msg_id, ev in events.read(group, CONSUMER, block_ms=5000):
                        _handle(group, handlers, msg_id, ev)
            except redis.RedisError as exc:
                log.warning("[%s] Redis indisponível (%s); nova tentativa em 3s", group, exc)
                stop.wait(3)
            except Exception:
                log.exception("[%s] erro inesperado; nova tentativa em 3s", group)
                stop.wait(3)


def relay_loop(app, stop):
    with app.app_context():
        while not stop.is_set():
            try:
                sent = events.relay_pending()
                if sent:
                    log.info("[relay] %d evento(s) do outbox publicados no stream", sent)
            except Exception:
                log.exception("[relay] falha ao publicar o outbox")
            stop.wait(2)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("neo4j").setLevel(logging.WARNING)  # notificações informativas do servidor
    app = create_app()
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    threads = [threading.Thread(target=relay_loop, args=(app, stop), name="relay", daemon=True)]
    for group, handlers in AGENTS.items():
        threads.append(threading.Thread(target=consume, args=(app, group, handlers, stop), name=group, daemon=True))
    for t in threads:
        t.start()
    log.info("Agentes em execução: %s", ", ".join(AGENTS))
    while not stop.is_set():
        time.sleep(1)
    log.info("Encerrando agentes...")


if __name__ == "__main__":
    main()
