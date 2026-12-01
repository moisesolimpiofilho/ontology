"""Resiliência da mensageria (executado em etapas por um script externo que para/sobe o Redis).

  python tests/e2e_resilience.py preparar   -> cria proposta em validação; imprime o id
  python tests/e2e_resilience.py aprovar ID -> aprova (Redis fora: evento deve ficar no outbox)
  python tests/e2e_resilience.py conferir ID -> após o Redis voltar: outbox vazio e pacote pronto
  python tests/e2e_resilience.py ingestao   -> enfileira uma ingestão direto (sem chave de API)
                                              e confere que o agente registra o erro no trabalho
"""
import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

BASE = "http://localhost:5000"
PWD = os.environ.get("SEED_PASSWORD", "ontocube123")


class Client:
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, method, path, body=None, raw=False):
        req = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body is not None else None,
                                     method=method)
        req.add_header("Content-Type", "application/json")
        req.add_header("X-OntoCube", "1")
        try:
            with self.opener.open(req) as resp:
                text = resp.read().decode()
                return resp.status, (text if raw else json.loads(text or "null"))
        except urllib.error.HTTPError as e:
            text = e.read().decode()
            try:
                return e.code, json.loads(text)
            except json.JSONDecodeError:
                return e.code, text

    def login(self, user):
        assert self.call("POST", "/api/auth/login", {"username": user, "password": PWD})[0] == 200


stage = sys.argv[1]
eng, esp = Client(), Client()
eng.login("engenheiro")
esp.login("especialista")

if stage == "preparar":
    _, ontos = eng.call("GET", "/api/ontologies")
    onto = max((o for o in ontos if o["name"].startswith("E2E ")), key=lambda o: o["id"])
    _, pr = esp.call("POST", "/api/proposals", {"ontology_id": onto["id"], "title": "Resiliência",
                                                "description": "x", "justification": "y"})
    esp.call("POST", f"/api/proposals/{pr['id']}/actions/iniciar_analise")
    ns = onto["iri"] + "#"
    cls = (f'<owl:Class rdf:about="{ns}Resiliente"><rdfs:label>Resiliente</rdfs:label><rdfs:comment>c</rdfs:comment>'
           f'<dcterms:source>s</dcterms:source><dcterms:creator>e</dcterms:creator></owl:Class>')
    head = (f'<?xml version="1.0"?><rdf:RDF xmlns:owl="http://www.w3.org/2002/07/owl#" '
            f'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#" '
            f'xmlns:dcterms="http://purl.org/dc/terms/"><owl:Ontology rdf:about="{onto["iri"]}"/>')
    _, pr = esp.call("POST", f"/api/proposals/{pr['id']}/working-copy",
                     {"base_export": head + "</rdf:RDF>", "new_export": head + cls + "</rdf:RDF>", "submit": True})
    print("PROPOSTA", pr["id"], pr["status"])

elif stage == "aprovar":
    pid = sys.argv[2]
    s, p = eng.call("POST", f"/api/proposals/{pid}/actions/aprovar")
    _, ev = eng.call("GET", "/api/governance/events?limit=20")
    print("APROVAR", s, p.get("status"), "| outbox pendente:", ev["bus"]["outbox_pending"],
          "| redis online:", ev["bus"]["online"])

elif stage == "conferir":
    pid = sys.argv[2]
    for _ in range(90):
        _, p = eng.call("GET", f"/api/proposals/{pid}")
        if (p.get("publication_package") or {}).get("status") in ("pronta", "erro", "bloqueada"):
            break
        time.sleep(1)
    _, ev = eng.call("GET", "/api/governance/events?limit=20")
    print("CONFERIR pacote:", (p.get("publication_package") or {}).get("status"),
          "| versão:", (p.get("publication_package") or {}).get("proposed_version"),
          "| outbox pendente:", ev["bus"]["outbox_pending"], "| redis online:", ev["bus"]["online"])

elif stage == "ingestao":
    from app import create_app
    from services import auth, db, events, governance
    app = create_app()
    with app.app_context():
        onto = db.fetch_one("SELECT id FROM ontologies WHERE name LIKE 'E2E %%' ORDER BY id DESC LIMIT 1")
        user = auth.get_user_by_username("engenheiro")
        with db.transaction() as cur:  # mesmo caminho de request_ingestion, sem a checagem da chave
            job_id = governance._create_job(cur, "ontology_learning", onto["id"], None, user["id"],
                                            {"text": "O professor leciona.", "source": "teste", "max_candidates": 5})
            events.emit(cur, "agente.ingestao_solicitada", f"job:{job_id}",
                        {"job_id": job_id, "ontology_id": onto["id"]}, user["id"])
        events.relay_pending()
        for _ in range(30):
            job = governance.get_job(job_id)
            if job["status"] in ("concluido", "erro"):
                break
            time.sleep(1)
        print("INGESTAO job", job_id, "status:", job["status"], "| erro:", job["error"])
