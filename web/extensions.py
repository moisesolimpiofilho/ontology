import os
from contextlib import closing

import psycopg2
from neo4j import GraphDatabase
from pymongo import MongoClient

# Variáveis globais que serão inicializadas no app.py
neo4j_driver = None
mongo_client = None

# Chave do advisory lock que serializa o preparo do Postgres entre processos (app e agentes)
BOOT_LOCK_KEY = 7_407_001


def init_db_clients(app):
    global neo4j_driver, mongo_client

    # Neo4j
    # Timeouts curtos: com o Neo4j fora do ar o upload falha rápido (padrão do driver passa de 1 min)
    neo4j_driver = GraphDatabase.driver(
        app.config['NEO4J_URI'],
        auth=(app.config['NEO4J_USER'], app.config['NEO4J_PASSWORD']),
        connection_timeout=5,
        connection_acquisition_timeout=10,
        max_transaction_retry_time=5,
    )
    # Constraints de unicidade (também criam índice, evitando full scan nos MERGE).
    # execute_query repete erros transitórios: o app e o worker dos agentes criam as constraints
    # ao mesmo tempo no primeiro boot, e o Neo4j pode abortar um deles com DeadlockDetected.
    try:
        neo4j_driver.execute_query(
            "CREATE CONSTRAINT class_uri IF NOT EXISTS FOR (c:Class) REQUIRE c.uri IS UNIQUE")
        neo4j_driver.execute_query(
            "CREATE CONSTRAINT individual_uri IF NOT EXISTS FOR (i:Individual) REQUIRE i.uri IS UNIQUE")
        from services import rdf_store
        rdf_store.ensure_schema()
        print("[DB] Neo4j conectado e constraints verificadas.")
    except Exception as e:
        print(f"[DB] Aviso: Neo4j indisponível no boot: {e}")

    # MongoDB
    mongo_client = MongoClient(app.config['MONGO_URI'])

    # Postgres (psycopg2 direto, sem pool). Aplica o schema da governança e cria as contas iniciais.
    # O app e o worker dos agentes sobem juntos: o advisory lock serializa schema + seed (senão o
    # CREATE concorrente num banco vazio falha com chave duplicada). Fechar a conexão libera o lock.
    schema_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")
    try:
        with closing(psycopg2.connect(app.config['PG_DSN'])) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_lock(%s)", (BOOT_LOCK_KEY,))
            conn.commit()
            with conn.cursor() as cur, open(schema_path, encoding="utf-8") as f:
                cur.execute(f.read())
            conn.commit()
            with app.app_context():
                from services.auth import seed_users
                seed_users(app.config['SEED_PASSWORD'], app.config['DEFAULT_USERS_PASSWORD'])
        print("[DB] Postgres conectado e schema de governança verificado.")
    except Exception as e:
        print(f"[DB] Aviso: Postgres indisponível no boot: {e}")
