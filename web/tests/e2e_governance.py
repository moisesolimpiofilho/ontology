"""Teste ponta a ponta do fluxo de governança contra a API em execução (com o serviço de agentes).

Uso (dentro do container):  python tests/e2e_governance.py [http://localhost:5000]
Cria dados reais (ontologia de teste com IRI único, propostas, versões).

Papéis: o Especialista de Domínio faz os ajustes e o Engenheiro de Conhecimento aprova. A aprovação
gera o evento proposta.aprovada no Redis Stream; o agente de publicação prepara o pacote e o
Engenheiro publica.
"""
import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:5000"
PWD = os.environ.get("SEED_PASSWORD", "ontocube123")
STAMP = str(int(time.time()))
IRI = f"http://example.org/e2e{STAMP}"
NS = IRI + "#"


class Client:
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, method, path, body=None, csrf=True, raw=False):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(BASE + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if csrf:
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
        status, body = self.call("POST", "/api/auth/login", {"username": user, "password": PWD})
        assert status == 200, body
        return body


def owl(body):
    return f"""<?xml version="1.0"?>
<rdf:RDF xmlns="{NS}" xmlns:owl="http://www.w3.org/2002/07/owl#"
  xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
  xmlns:dcterms="http://purl.org/dc/terms/">
  <owl:Ontology rdf:about="{IRI}"/>
{body}
</rdf:RDF>"""


PESSOA = f"""  <owl:Class rdf:about="{NS}Pessoa"><rdfs:label>Pessoa</rdfs:label>
    <rdfs:comment>Ser humano.</rdfs:comment><dcterms:source>Dicionário</dcterms:source>
    <dcterms:creator>Especialista</dcterms:creator></owl:Class>
  <owl:Class rdf:about="{NS}Curso"><owl:disjointWith rdf:resource="{NS}Pessoa"/></owl:Class>"""
PROFESSOR_SEM_FAIR = f"""  <owl:Class rdf:about="{NS}Professor"><rdfs:subClassOf rdf:resource="{NS}Pessoa"/></owl:Class>"""


def fair_class(name, parent="Pessoa"):
    return (f'  <owl:Class rdf:about="{NS}{name}"><rdfs:subClassOf rdf:resource="{NS}{parent}"/>'
            f'<rdfs:label>{name}</rdfs:label><rdfs:comment>Def. de {name}.</rdfs:comment>'
            f'<dcterms:source>Regimento</dcterms:source><dcterms:creator>Especialista</dcterms:creator></owl:Class>')


results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("OK   " if cond else "FAIL ") + name + (f"  -> {detail}" if not cond and detail else ""))


def wait_package(client, pid, timeout=180):
    """Espera o agente de publicação (consumidor do Redis Stream) preparar o pacote."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        _, p = client.call("GET", f"/api/proposals/{pid}")
        pkg = p.get("publication_package") or {}
        if pkg.get("status") in ("pronta", "erro", "bloqueada"):
            return p
        time.sleep(1)
    return p


anon, eng, esp, stk = Client(), Client(), Client(), Client()

# --- login opcional / proteção --------------------------------------------
s, me = anon.call("GET", "/api/auth/me")
check("visitante: /me sem usuário", s == 200 and me["user"] is None)
s, _ = anon.call("GET", "/api/ontologies")
check("visitante: consulta exige login (401)", s == 401)
s, _ = eng.call("POST", "/api/auth/login", {"username": "engenheiro", "password": PWD}, csrf=False)
check("POST sem cabeçalho CSRF é recusado (403)", s == 403)
check("login engenheiro (aprova e publica)", {"validar_alteracao", "publicar_versao"} <= set(eng.login("engenheiro")["permissions"]))
esp_me = esp.login("especialista")
check("login especialista (faz os ajustes)", {"analisar_proposta", "submeter_verificacao"} <= set(esp_me["permissions"])
      and "validar_alteracao" not in esp_me["permissions"])
stk.login("stakeholder")

# --- cadastro ---------------------------------------------------------------
s, onto = eng.call("POST", "/api/ontologies", {"name": f"E2E {STAMP}", "iri": IRI, "license": "CC-BY-4.0",
                                                "content": owl(PESSOA)})
check("engenheiro cadastra ontologia v1.0.0", s == 201 and onto["current_version"] == "1.0.0", onto)
oid = onto["id"]

# --- solicitação, ajustes (Especialista) e verificação ------------------------
s, p = stk.call("POST", "/api/proposals", {"ontology_id": oid, "title": "Incluir Professor",
                                           "description": "Precisamos representar professores.",
                                           "justification": "Projeto RADIAR usa o conceito.",
                                           "affected_elements": "Professor", "source": "Regimento"})
check("stakeholder abre solicitação (Pendente)", s == 201 and p["status"] == "pendente", p)
pid = p["id"]
s, _ = eng.call("POST", f"/api/proposals/{pid}/actions/iniciar_analise")
check("engenheiro não assume os ajustes (403)", s == 403)
s, p = esp.call("POST", f"/api/proposals/{pid}/actions/iniciar_analise")
check("especialista inicia análise", s == 200 and p["status"] == "em_analise" and p["assignee_name"].startswith("Especialista"), p)

s, p = esp.call("POST", f"/api/proposals/{pid}/working-copy",
                {"base_export": owl(PESSOA), "new_export": owl(PESSOA + PROFESSOR_SEM_FAIR), "submit": True})
check("submissão sem metadados FAIR -> Inconsistente", s == 200 and p["status"] == "inconsistente", p.get("status"))
s, p = esp.call("POST", f"/api/proposals/{pid}/working-copy",
                {"base_export": owl(PESSOA + PROFESSOR_SEM_FAIR), "new_export": owl(PESSOA + fair_class("Professor")),
                 "submit": True})
check("ajuste com FAIR -> Em validação", s == 200 and p["status"] == "em_validacao", p.get("status"))
check("raciocinador: consistente", p["check_report"]["reasoner"]["status"] == "consistent")

# --- aprovação (Engenheiro) -> evento -> agente prepara -> publicação -----------
s, _ = esp.call("POST", f"/api/proposals/{pid}/actions/aprovar")
check("especialista não aprova (403)", s == 403)
s, _ = eng.call("POST", f"/api/proposals/{pid}/actions/rejeitar", {"reason": ""})
check("rejeição exige justificativa (400)", s == 400)
s, p = eng.call("POST", f"/api/proposals/{pid}/actions/aprovar", {"reason": "Conceito correto."})
check("engenheiro aprova", s == 200 and p["status"] == "aprovada", p)
check("aprovação aciona o agente (pacote 'preparando')", (p.get("publication_package") or {}).get("status") in ("preparando", "pronta"))
s, err = eng.call("POST", f"/api/proposals/{pid}/actions/publicar")
check("publicar antes do pacote: bloqueado ou pacote já pronto", s in (409, 200) if s == 200 else "agente" in err.get("error", ""), err)
published_early = s == 200
p = wait_package(eng, pid)
pkg = p.get("publication_package") or {}
if not published_early:
    check("agente de publicação preparou o pacote", pkg.get("status") == "pronta", pkg)
    check("pacote: versão 1.1.0 (minor)", pkg.get("proposed_version") == "1.1.0" and pkg.get("impact") == "minor", pkg)
    check("pacote: reverificação do raciocinador", (pkg.get("reasoner") or {}).get("status") == "consistent")
    check("pacote tem notas (LLM ou determinísticas)", "Professor" in (pkg.get("release_notes_md") or ""))
    ev_actions = [e["action"] for e in p["events"]]
    check("histórico registra a preparação pelo agente", "preparacao_pronta" in ev_actions, ev_actions)
    s, _ = stk.call("POST", f"/api/proposals/{pid}/actions/publicar")
    check("stakeholder não publica (403)", s == 403)
    notes = "Notas revisadas pelo Engenheiro: inclui Professor."
    s, pub = eng.call("POST", f"/api/proposals/{pid}/actions/publicar", {"release_notes": notes})
    check("engenheiro publica v1.1.0", s == 200 and pub["version"] == "1.1.0", pub)
    s, doc = stk.call("GET", f"/api/ontologies/{oid}/versions/1.1.0")
    check("documentação traz as notas revisadas", notes in (doc.get("documentation") or ""))

# --- separação de responsabilidades ------------------------------------------
s, p3 = eng.call("POST", "/api/proposals", {"ontology_id": oid, "title": "Incluir Monitor", "description": "x",
                                            "justification": "y"})
esp.call("POST", f"/api/proposals/{p3['id']}/actions/iniciar_analise")
_, cur = esp.call("GET", f"/api/proposals/{p3['id']}/working-copy", raw=True)
check("cópia de trabalho parte da v1.1.0", "Professor" in cur)
s, p3 = esp.call("POST", f"/api/proposals/{p3['id']}/working-copy",
                 {"base_export": owl(PESSOA), "new_export": owl(PESSOA + fair_class("Monitor")), "submit": True})
s, err = eng.call("POST", f"/api/proposals/{p3['id']}/actions/aprovar")
check("engenheiro não aprova a própria solicitação (409)", s == 409 and "própria" in err.get("error", ""), err)
eng.call("POST", f"/api/proposals/{p3['id']}/actions/rejeitar", {"reason": "Teste de separação."})

# --- inconsistência lógica ------------------------------------------------------
s, p2 = stk.call("POST", "/api/proposals", {"ontology_id": oid, "title": "Curso é pessoa?",
                                            "description": "Tornar Curso subclasse de Pessoa.",
                                            "justification": "Teste de inconsistência."})
esp.call("POST", f"/api/proposals/{p2['id']}/actions/iniciar_analise")
bad = PESSOA.replace('<owl:disjointWith', f'<rdfs:subClassOf rdf:resource="{NS}Pessoa"/><owl:disjointWith')
ind = f'  <owl:NamedIndividual rdf:about="{NS}c1"><rdf:type rdf:resource="{NS}Curso"/></owl:NamedIndividual>'
s, p2 = esp.call("POST", f"/api/proposals/{p2['id']}/working-copy",
                 {"base_export": owl(PESSOA), "new_export": owl(bad + ind), "submit": True})
rep = (p2.get("check_report") or {}).get("reasoner", {})
check("raciocinador barra proposta inconsistente", p2.get("status") == "inconsistente"
      and (rep.get("status") == "inconsistent" or rep.get("unsatisfiable")), rep)
s, p2 = eng.call("POST", f"/api/proposals/{p2['id']}/actions/rejeitar", {"reason": "Curso não é pessoa."})
check("rejeição registrada com justificativa", s == 200 and p2["status"] == "rejeitada")

# --- concorrência: duas propostas sobre a mesma base ---------------------------
def prepare(title, cls_xml):
    _, pr = stk.call("POST", "/api/proposals", {"ontology_id": oid, "title": title, "description": "x",
                                               "justification": "y"})
    esp.call("POST", f"/api/proposals/{pr['id']}/actions/iniciar_analise")
    _, pr = esp.call("POST", f"/api/proposals/{pr['id']}/working-copy",
                     {"base_export": owl(PESSOA), "new_export": owl(PESSOA + cls_xml), "submit": True})
    return pr


pa, pb = prepare("Incluir Tutor", fair_class("Tutor")), prepare("Incluir Bolsista", fair_class("Bolsista"))
eng.call("POST", f"/api/proposals/{pa['id']}/actions/aprovar")
eng.call("POST", f"/api/proposals/{pb['id']}/actions/aprovar")
wait_package(eng, pa["id"])
wait_package(eng, pb["id"])
s, pub_a = eng.call("POST", f"/api/proposals/{pa['id']}/actions/publicar")
check("primeira publicada como v1.2.0", s == 200 and pub_a["version"] == "1.2.0", pub_a)
s, err = eng.call("POST", f"/api/proposals/{pb['id']}/actions/publicar")
check("segunda bloqueada: base desatualizada (409)", s == 409, err)
s, pb = esp.call("POST", f"/api/proposals/{pb['id']}/actions/reabrir_base_atual")
check("especialista reabre sobre a v1.2.0", s == 200 and pb["status"] == "em_analise" and pb["base_version"] == "1.2.0", pb)
esp.call("POST", f"/api/proposals/{pb['id']}/working-copy",
         {"base_export": owl(PESSOA), "new_export": owl(PESSOA + fair_class("Bolsista")), "submit": True})
eng.call("POST", f"/api/proposals/{pb['id']}/actions/aprovar")
wait_package(eng, pb["id"])
s, pub_b = eng.call("POST", f"/api/proposals/{pb['id']}/actions/publicar")
check("segunda publicada como v1.3.0", s == 200 and pub_b["version"] == "1.3.0", pub_b)

# --- mensageria (Redis Streams) e agentes -------------------------------------
s, bus = eng.call("GET", "/api/governance/events?limit=300")
groups = {g["name"]: g for g in bus["bus"]["groups"]}
check("mensageria online", bus["bus"]["online"] and bus["bus"]["length"] > 0, bus["bus"])
check("dois agentes inscritos no stream", {"agente-publicacao", "agente-ontology-learning"} <= set(groups), groups)
check("outbox sem pendências", bus["bus"]["outbox_pending"] == 0, bus["bus"])
types = {e["type"] for e in bus["events"]}
check("eventos do fluxo emitidos", {"proposta.criada", "proposta.aprovada", "publicacao.preparada",
                                     "proposta.publicada"} <= types, sorted(types))
check("todos os eventos publicados no stream", all(e["published_at"] for e in bus["events"]))
check("trabalhos do agente de publicação concluídos",
      any(j["kind"] == "preparar_publicacao" and j["status"] == "concluido" for j in bus["jobs"]))
s, res = eng.call("POST", "/api/agent/run", {"ontology_id": oid, "text": "texto", "source": "s"})
check("ingestão sem ANTHROPIC_API_KEY -> 503 (ou 202 com chave)", s in (503, 202), res)

# --- histórico ----------------------------------------------------------------
s, res = stk.call("POST", f"/api/ontologies/{oid}/cdl", {"query": "HISTORY Professor"})
check("CDL HISTORY Professor", s == 200 and [r["version"] for r in res["rows"]][:1] == ["1.1.0"], res)
s, git = eng.call("GET", f"/api/ontologies/{oid}/git-log")
check("Git: tags até v1.3.0", s == 200 and {"v1.0.0", "v1.1.0", "v1.2.0", "v1.3.0"} <= set(git["tags"]), git.get("tags"))

failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} verificações passaram.")
sys.exit(1 if failed else 0)
