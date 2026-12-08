"""Teste ponta a ponta das notificações entre os papéis, contra a API em execução (com os agentes).

Uso (dentro do container):  python tests/e2e_notifications.py [http://localhost:5000]
Cria dados reais (ontologia de teste com IRI único e propostas). Usa as contas padrão
pessoa.especialista, pessoa.engenheiro e pessoa.stakeholder (senha em DEFAULT_USERS_PASSWORD).

Para cada passagem de bola confere que quem precisa agir recebe o aviso e que quem agiu não recebe.
As verificações filtram pela proposta criada aqui, então rodar com outros dados no banco não interfere.
"""
import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:5000"
PWD = os.environ.get("DEFAULT_USERS_PASSWORD", "Sardinha123!")
STAMP = str(int(time.time()))
results = []


class Client:
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, method, path, body=None):
        req = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body is not None else None,
                                     method=method)
        req.add_header("Content-Type", "application/json")
        req.add_header("X-OntoCube", "1")
        try:
            with self.opener.open(req) as resp:
                return resp.status, json.loads(resp.read().decode() or "null")
        except urllib.error.HTTPError as e:
            text = e.read().decode()
            try:
                return e.code, json.loads(text)
            except json.JSONDecodeError:
                return e.code, text

    def login(self, user):
        status, body = self.call("POST", "/api/auth/login", {"username": user, "password": PWD})
        assert status == 200, (user, body)


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("OK   " if cond else "FAIL ") + name + (f"  -> {detail}" if not cond and detail else ""))


def owl(body, iri):
    return f"""<?xml version="1.0"?>
<rdf:RDF xmlns="{iri}#" xmlns:owl="http://www.w3.org/2002/07/owl#"
  xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
  xmlns:dcterms="http://purl.org/dc/terms/">
  <owl:Ontology rdf:about="{iri}"/>
{body}
</rdf:RDF>"""


def fair_class(name, iri, parent="Pessoa"):
    return (f'  <owl:Class rdf:about="{iri}#{name}"><rdfs:subClassOf rdf:resource="{iri}#{parent}"/>'
            f'<rdfs:label>{name}</rdfs:label><rdfs:comment>Def. de {name}.</rdfs:comment>'
            f'<dcterms:source>Regimento</dcterms:source><dcterms:creator>Especialista</dcterms:creator></owl:Class>')


def wait_package(client, pid, timeout=180):
    deadline = time.time() + timeout
    while time.time() < deadline:
        _, p = client.call("GET", f"/api/proposals/{pid}")
        if (p.get("publication_package") or {}).get("status") in ("pronta", "erro", "bloqueada"):
            return p
        time.sleep(1)
    return p


eng, esp, stk = Client(), Client(), Client()
eng.login("pessoa.engenheiro")
esp.login("pessoa.especialista")
stk.login("pessoa.stakeholder")


def inbox(client, pid):
    """Tipos das notificações do usuário para a proposta, da mais antiga para a mais nova."""
    _, data = client.call("GET", "/api/notifications?limit=100")
    return [n["kind"] for n in reversed(data["items"]) if n["proposal_id"] == pid]


def got(client, pid, kind):
    return kind in inbox(client, pid)


iri = f"http://example.org/notif{STAMP}"
PESSOA = f"""  <owl:Class rdf:about="{iri}#Pessoa"><rdfs:label>Pessoa</rdfs:label>
    <rdfs:comment>Ser humano.</rdfs:comment><dcterms:source>Dicionário</dcterms:source>
    <dcterms:creator>Especialista</dcterms:creator></owl:Class>"""
s, onto = eng.call("POST", "/api/ontologies", {"name": f"Notificações {STAMP}", "iri": iri,
                                                "license": "CC-BY-4.0", "content": owl(PESSOA, iri)})
check("engenheiro cadastra a ontologia de teste", s == 201, onto)
oid = onto["id"]

# 1. Solicitação -> Especialista é avisado
s, p = stk.call("POST", "/api/proposals", {"ontology_id": oid, "title": "Incluir Professor",
                                           "description": "Representar professores.", "justification": "Demo."})
pid = p["id"]
check("nova solicitação: especialista recebe 'nova_solicitacao'", got(esp, pid, "nova_solicitacao"), inbox(esp, pid))
check("quem abriu a solicitação não recebe o próprio aviso", inbox(stk, pid) == [], inbox(stk, pid))

# 2. Especialista assume -> quem pediu é avisado
esp.call("POST", f"/api/proposals/{pid}/actions/iniciar_analise")
check("em análise: stakeholder (quem pediu) recebe 'em_analise'", got(stk, pid, "em_analise"), inbox(stk, pid))

# 3. Submissão inconsistente não chega ao engenheiro; a consistente chega como 'aguardando validação'
esp.call("POST", f"/api/proposals/{pid}/working-copy",
         {"base_export": owl(PESSOA, iri),
          "new_export": owl(PESSOA + f'  <owl:Class rdf:about="{iri}#Professor"/>', iri), "submit": True})
check("submissão inconsistente: engenheiro não é avisado", not got(eng, pid, "aguardando_validacao"), inbox(eng, pid))
s, p = esp.call("POST", f"/api/proposals/{pid}/working-copy",
                {"base_export": owl(PESSOA, iri), "new_export": owl(PESSOA + fair_class("Professor", iri=iri), iri),
                 "submit": True})
check("submissão consistente: status Em validação", p.get("status") == "em_validacao", p.get("status"))
check("aguardando validação: engenheiro recebe 'aguardando_validacao'", got(eng, pid, "aguardando_validacao"),
      inbox(eng, pid))

# 4. Engenheiro pede ajustes -> especialista é avisado; ressubmissão volta ao engenheiro
eng.call("POST", f"/api/proposals/{pid}/actions/solicitar_ajustes", {"reason": "Detalhe a definição."})
check("ajustes solicitados: especialista recebe 'ajustes_solicitados'", got(esp, pid, "ajustes_solicitados"),
      inbox(esp, pid))
esp.call("POST", f"/api/proposals/{pid}/working-copy",
         {"base_export": owl(PESSOA, iri), "new_export": owl(PESSOA + fair_class("Professor", iri=iri), iri),
          "submit": True})
check("ressubmissão: engenheiro recebe de novo 'aguardando_validacao'",
      inbox(eng, pid).count("aguardando_validacao") == 2, inbox(eng, pid))

# 5. Comentário -> participantes são avisados, o autor não
eng.call("POST", f"/api/proposals/{pid}/comments", {"body": "Ficou ótimo, vou aprovar."})
check("comentário: especialista e stakeholder recebem 'comentario'",
      got(esp, pid, "comentario") and got(stk, pid, "comentario"))
check("comentário: o autor não recebe o próprio aviso", not got(eng, pid, "comentario"), inbox(eng, pid))

# 6. Aprovação -> especialista e quem pediu; agente prepara -> engenheiro recebe 'pronta para publicar'
s, p = eng.call("POST", f"/api/proposals/{pid}/actions/aprovar", {"reason": "Correto."})
check("aprovada: especialista e stakeholder recebem 'aprovada'",
      got(esp, pid, "aprovada") and got(stk, pid, "aprovada"))
p = wait_package(eng, pid)
check("agente preparou o pacote", (p.get("publication_package") or {}).get("status") == "pronta",
      p.get("publication_package"))
check("pacote pronto: engenheiro recebe 'pronta_para_publicar' (enviada pelo agente)",
      got(eng, pid, "pronta_para_publicar"), inbox(eng, pid))

# 7. Publicação -> especialista e quem pediu
s, pub = eng.call("POST", f"/api/proposals/{pid}/actions/publicar")
check("engenheiro publica v1.1.0", s == 200 and pub.get("version") == "1.1.0", pub)
check("publicada: especialista e stakeholder recebem 'publicada'",
      got(esp, pid, "publicada") and got(stk, pid, "publicada"))

# 8. Rejeição em outra proposta
_, p2 = stk.call("POST", "/api/proposals", {"ontology_id": oid, "title": "Remover Curso",
                                            "description": "x", "justification": "y"})
esp.call("POST", f"/api/proposals/{p2['id']}/actions/iniciar_analise")
esp.call("POST", f"/api/proposals/{p2['id']}/working-copy",
         {"base_export": owl(PESSOA, iri), "new_export": owl(PESSOA + fair_class("Monitor", iri=iri), iri),
          "submit": True})
eng.call("POST", f"/api/proposals/{p2['id']}/actions/rejeitar", {"reason": "Fora do escopo."})
check("rejeitada: especialista e stakeholder recebem 'rejeitada'",
      got(esp, p2["id"], "rejeitada") and got(stk, p2["id"], "rejeitada"))

# 9. Leitura: cada um marca as próprias; ninguém marca as dos outros
_, mine = esp.call("GET", "/api/notifications")
unread_before = mine["unread"]
first = next(n for n in mine["items"] if not n["read_at"])
_, after = esp.call("POST", f"/api/notifications/{first['id']}/read")
check("marcar uma como lida reduz o contador", after["unread"] == unread_before - 1,
      (unread_before, after["unread"]))
_, stk_box = stk.call("GET", "/api/notifications")
other = next(n for n in stk_box["items"] if not n["read_at"])
esp.call("POST", f"/api/notifications/{other['id']}/read")
_, stk_box2 = stk.call("GET", "/api/notifications")
check("ninguém marca notificação de outro usuário",
      next(n for n in stk_box2["items"] if n["id"] == other["id"])["read_at"] is None)
_, after = esp.call("POST", "/api/notifications/read-all")
check("marcar todas como lidas zera o contador", after["unread"] == 0, after["unread"])

failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} verificações passaram.")
sys.exit(1 if failed else 0)
