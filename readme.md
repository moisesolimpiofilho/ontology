# OntoCube 3D — Guia de Execução, Governança e Banco de Dados

Editor e visualizador 3D de ontologias OWL/RDF com uma **camada de governança** (modelo PocGov): papéis e permissões, solicitações de alteração (issues), verificação automática com raciocinador OWL DL e metadados FAIR, validação humana, publicação com versionamento semântico em Git, Version Log com consultas temporais (CDL) e um Agente LLM de Ontology Learning.

Sobe com **Docker Compose**: aplicação Flask + serviço de agentes LLM + Neo4j + PostgreSQL + MongoDB + Redis (mensageria).

## 📋 Pré-requisitos
*   [Docker](https://docs.docker.com/get-docker/) com o plugin [Docker Compose](https://docs.docker.com/compose/install/) (no Ubuntu/WSL: `sudo apt install docker-compose-v2`).

## 🚀 Como iniciar o projeto

1. Na pasta raiz do projeto (onde está o `docker-compose.yml`):
   ```bash
   docker compose up -d --build
   ```
2. Confira os containers (os três bancos devem ficar `healthy`):
   ```bash
   docker compose ps
   ```
3. Acesse **[http://localhost:5000](http://localhost:5000)**.

> Para parar: `docker compose down`. Para parar **e apagar todos os dados** (bancos e repositórios Git das ontologias): `docker compose down -v`.

## 👤 Login obrigatório e papéis

*   **Sem login não há acesso:** qualquer página leva à tela de login (`/login`) e a API responde `401`. Não existe modo visitante nem autocadastro.
*   **Com login:** o editor 3D abre e o painel **🏛️ Governança** libera as funções de acordo com o papel:

| Papel | Pode |
|---|---|
| Especialista de Domínio | **Faz os ajustes**: assume a solicitação, edita a cópia de trabalho e submete à verificação. |
| Engenheiro de Conhecimento | **Aprova**: valida, aprova, rejeita, solicita ajustes e corrige triplas durante a validação; publica o pacote preparado pelo agente; cadastra ontologias e dispara a ingestão do Agente LLM. |
| Stakeholder | Visualizar a ontologia e sua evolução (versões e diff), registrar solicitações, comentar. **Não exporta nem altera nada**: no editor só ficam Governança, Explorador, Inspetor (somente leitura) e o palco 3D. |
| Agentes LLM (automáticos) | **agente-publicacao**: reage à aprovação e prepara a publicação. **agente-ontology-learning**: gera candidatos e abre solicitações. Nunca aprovam nem publicam. |

Contas padrão, garantidas em todo boot (inclusive em bancos que já têm usuários), todas com a senha `Sardinha123!` (configurável em `DEFAULT_USERS_PASSWORD`):

| Usuário | Papel |
|---|---|
| `pessoa.especialista` | Especialista de Domínio |
| `pessoa.engenheiro` | Engenheiro de Conhecimento |
| `pessoa.stakeholder` | Stakeholder |

Além delas, no primeiro boot (banco sem usuários) são criadas três contas de demonstração: `engenheiro`, `especialista` e `stakeholder`, todas com a senha definida em `SEED_PASSWORD` (veja `.env.example`). Novas contas só são criadas pela administração:

```bash
docker exec -it flask_app flask --app app create-user maria especialista --name "Maria Silva"
```

## 🏛️ Fluxo de governança

1. **Solicitação** (qualquer papel): fica *Pendente*.
2. **Ajustes** (Especialista de Domínio): *Em análise*; a versão oficial vira a base e a cópia de trabalho fica no branch Git `proposta/<id>`. O Especialista abre a cópia no editor 3D, ajusta e salva (cada salvamento é um commit).
3. **Verificação automática** ao submeter: raciocinador **HermiT** (OWL 2 DL, cobre SHOIN(D)), metadados **FAIR** (`rdfs:label`, `rdfs:comment`, `dcterms:source`, `dcterms:creator`) nos elementos novos/alterados e **diff semântico** com o impacto (major/minor/patch). Resultado: *Em validação* ou *Inconsistente*.
4. **Aprovação** (Engenheiro de Conhecimento): revisa no editor com o diff destacado e aprova, rejeita (com justificativa) ou solicita ajustes. Quem fez os ajustes nas triplas não aprova a própria alteração; quem só abriu a solicitação (por exemplo, o Engenheiro que carregou a evolução) pode aprovar.
5. **Evento → agente LLM**: a aprovação emite `proposta.aprovada` na mensageria (Redis Streams). O **agente de publicação** consome o evento, reverifica com o raciocinador, calcula a versão e escreve as notas de versão com o LLM configurado (sem chave de API, gera as notas a partir do diff).
6. **Publicação** (Engenheiro): revisa/edita as notas do pacote e publica: preenche `owl:versionInfo`, `owl:versionIRI`, `owl:priorVersion` e `dcterms:license`, faz merge + tag `vX.Y.Z`, registra o Version Log (inclusive as inferências materializadas), gera a documentação e atualiza Mongo e Neo4j.

### 🔔 Notificações

Toda passagem de bola entre os papéis avisa quem precisa agir, pelo sino ao lado do nome (também no cabeçalho da Governança). O aviso aparece sozinho em até 10 s, sem recarregar a página, e o clique abre a solicitação.

| Quando | Quem é avisado |
|---|---|
| Nova solicitação (inclusive a gerada pelo Agente LLM) | Especialistas de Domínio |
| Especialista assume a solicitação | Quem pediu |
| Ajustes submetidos e verificação automática ok (**aguardando validação**) | Engenheiros de Conhecimento |
| Engenheiro solicita ajustes / corrige triplas | Especialista responsável |
| Aprovada / rejeitada | Especialista responsável e quem pediu |
| Agente preparou o pacote (**pronta para publicar**) ou falhou | Engenheiros de Conhecimento |
| Nova versão publicada | Especialista responsável, quem pediu e quem aprovou |
| Comentário | Participantes da solicitação e quem já comentou |
| Resultado da ingestão do Agente LLM | Quem disparou |

Quem executou a ação nunca recebe o próprio aviso. As notificações são gravadas na mesma transação da mudança de status (`services/notifications.py`).

A mensageria usa o padrão **outbox transacional**: o evento é gravado no Postgres na mesma transação da mudança e depois publicado no Redis; se o Redis estiver fora, ele é reenviado quando voltar. Acompanhe tudo em **🏛️ Governança → 📡 Eventos e agentes** ou com `docker logs -f agentes_llm`.

Os procedimentos operacionais (SOP-01 a 04) e as instruções de trabalho (WIN-01 a 04) estão em [`web/docs/governanca/`](web/docs/governanca/) e na aba **Procedimentos** do painel.

## ⚙️ Configuração

Copie `.env.example` para `.env` para trocar os padrões de desenvolvimento (o `.env` é ignorado pelo git).

| Variável | Para quê |
|---|---|
| `SECRET_KEY` | Assina o cookie de sessão do login. Com `FLASK_DEBUG=0` o app **não sobe** com a chave padrão do repositório nem com chave de menos de 32 caracteres (quem conhece a chave forja uma sessão sem senha). Gere uma com `python -c "import secrets; print(secrets.token_hex(32))"`. |
| `SEED_PASSWORD` | Senha das contas de demonstração criadas no primeiro boot. |
| `DEFAULT_USERS_PASSWORD` | Senha das contas padrão `pessoa.*` (padrão `Sardinha123!`; vazio desativa). |
| `LLM_PROVIDER` | Provedor dos agentes LLM: `gemini` (padrão), `openai` (GPT ou compatíveis) ou `anthropic` (Claude). Veja abaixo. |
| `LLM_API_KEY` | Chave do provedor. Vazia: a ingestão (Ontology Learning) fica desativada e o agente de publicação gera as notas sem LLM; o resto funciona. |
| `LLM_MODEL` / `LLM_BASE_URL` | Vazios usam o padrão do provedor (Gemini: `gemini-flash-latest`). Obrigatórios com `openai` fora da OpenAI. |
| `ANTHROPIC_API_KEY` / `LLM_EFFORT` | Só com `LLM_PROVIDER=anthropic` (a chave antiga continua valendo). |
| `REASONER_TIMEOUT` | Tempo máximo do HermiT por verificação (padrão 120 s). |
| `NEO4J_PASSWORD`, `POSTGRES_PASSWORD`, `MONGO_PASSWORD` | Senhas dos bancos. |
| `FLASK_DEBUG` | `1` (padrão) liga o hot reload; o código de `web/` é montado no container. Use `0` fora do ambiente local (exige `SECRET_KEY` própria). |
| `MAX_UPLOAD_MB` | Limite das requisições (padrão 10 MB). |

Todas as portas são publicadas apenas em `127.0.0.1`.

### 🤖 Chave do Agente LLM

O agente só precisa de um modelo que devolva JSON; o provedor é escolhido no `.env` (`web/services/llm_provider.py`).

**Google Gemini (padrão, gratuito):**

1. Entre em https://aistudio.google.com/apikey com uma conta Google e clique em **Create API key**.
2. No `.env` da raiz do projeto:
   ```env
   LLM_PROVIDER=gemini
   LLM_API_KEY=cole-a-chave-aqui
   ```
3. Recrie os containers: `docker compose up -d` (o `.env` só é lido na criação).
4. Na aba **Agente LLM** da Governança deve aparecer *Google Gemini · gemini-flash-latest*.

O plano gratuito tem limite de requisições por minuto e por dia; ao estourar, o agente mostra o aviso e basta tentar de novo depois. No plano gratuito o Google pode usar o conteúdo enviado para melhorar os modelos: não mande dados sigilosos.

**Outros provedores** (todos pelo modo compatível com a OpenAI, `LLM_PROVIDER=openai`):

| Provedor | `LLM_BASE_URL` | `LLM_MODEL` (exemplo) |
|---|---|---|
| OpenAI (GPT, pago) | vazio | `gpt-4o-mini` |
| Groq (gratuito com limite) | `https://api.groq.com/openai/v1` | `llama-3.3-70b-versatile` |
| OpenRouter (modelos `:free`) | `https://openrouter.ai/api/v1` | um modelo terminado em `:free` |
| Ollama (local, sem chave) | `http://host.docker.internal:11434/v1` | `llama3.1` (use qualquer texto em `LLM_API_KEY`) |

Com Claude: `LLM_PROVIDER=anthropic` e a chave em `LLM_API_KEY`.

## 🔌 API (resumo)

Todas as rotas exigem sessão de login, exceto `GET /login` e `POST /api/auth/login`. Requisições que alteram estado exigem também o cabeçalho `X-OntoCube: 1` (proteção contra CSRF).

| Rota | Descrição |
|---|---|
| `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me` | Entrar, sair e dados do usuário logado. |
| `GET/POST /api/ontologies` | Listar / cadastrar ontologia (versão inicial 1.0.0). |
| `GET /api/ontologies/<id>/versions/<v>[?format=owl]` | Versão publicada, documentação, download. |
| `GET /api/ontologies/<id>/neo4j` | Versão atual remontada **direto do Neo4j** (todas as triplas) em RDF/XML; é o que o botão *Abrir do Neo4j no editor* usa. |
| `GET /api/ontologies/<id>/git-log`, `/graph`, `/version-log` | Histórico Git, grafo no Neo4j, Version Log. |
| `POST /api/ontologies/<id>/cdl` | Consulta temporal CDL (`HISTORY`, `STATE ... AT`, `CHANGES ...`). |
| `GET/POST /api/ontologies/history` | Linha do tempo do editor 3D: lê / grava uma alteração (snapshot, versão pai, rótulo). |
| `GET/POST /api/proposals`, `GET /api/proposals/<id>` | Solicitações. |
| `POST /api/proposals/<id>/working-copy` | Salvar a cópia de trabalho (e opcionalmente submeter). |
| `POST /api/proposals/<id>/actions/<ação>` | `iniciar_analise`, `submeter`, `aprovar`, `rejeitar`, `solicitar_ajustes`, `reprocessar_preparacao`, `publicar` (aceita `release_notes` revisadas), `reabrir_base_atual`. |
| `POST /api/agent/run` | Enfileira uma ingestão para o agente de Ontology Learning (responde 202 com o trabalho). |
| `GET /api/agent/jobs/<id>` | Situação de um trabalho dos agentes. |
| `GET /api/notifications`, `POST /api/notifications/<id>/read`, `POST /api/notifications/read-all` | Notificações do usuário logado (lista, não lidas, marcar como lida). |
| `GET /api/governance/events` | Mensageria: stream, agentes (consumer groups), eventos recentes e trabalhos. |

## 🧪 Testes

```bash
# testes unitários (regras, diff semântico, CDL, FAIR, agente com cliente simulado, HermiT real)
docker exec flask_app sh -c "pip install -q -r requirements-dev.txt && python -m pytest tests -q"

# fluxo ponta a ponta contra a API em execução (cria dados de teste)
docker exec flask_app python tests/e2e_governance.py

# notificações entre os papéis (usa as contas pessoa.*)
docker exec flask_app python tests/e2e_notifications.py

# o serviço de agentes não tem hot reload: após mudar o código dele
docker compose restart agentes
```

---

## 🔐 Acesso aos bancos de dados

Credenciais padrão do `docker-compose.yml` (troque pelo `.env`).

| Banco | Acesso | Usuário / senha | Base |
|---|---|---|---|
| Neo4j | [http://localhost:7474](http://localhost:7474), `bolt://localhost:7687` | `neo4j` / `senha_forte_neo4j` | — |
| PostgreSQL | `localhost:5432` | `admin` / `senha_forte_postgres` | `meubanco` |
| MongoDB | `localhost:27017` (authSource `admin`) | `admin` / `senha_forte_mongo` | `ontocube` |

### O que fica em cada lugar

*   **PostgreSQL** (fonte da verdade): `users`, `ontologies`, `ontology_versions` (conteúdo de cada versão), `proposals`, `proposal_comments`, `proposal_events` (auditoria), `version_log`.
    ```bash
    docker exec -it postgres_db psql -U admin -d meubanco -c "SELECT id, title, status FROM proposals ORDER BY id;"
    ```
*   **Git** (fonte da verdade do conteúdo): um repositório por ontologia em `/data/repos/<slug>` (volume `ontology_repos`).
    ```bash
    docker exec -it flask_app git -C /data/repos/<slug> log --all --oneline --decorate
    ```
*   **MongoDB** (projeção): `ontology_snapshots` (cada versão publicada), `agent_runs` (execuções do Agente LLM) e `ontology_history` (linha do tempo do editor 3D).
    Cada alteração feita no editor vira uma entrada em `ontology_history` com o snapshot completo, a versão pai, o rótulo e a data; ao reabrir a aplicação, a linha do tempo da ontologia mais recente é restaurada. Na aba **Versões**, cada entrada lista as classes adicionadas (`+`) e removidas (`−`), e o campo de busca filtra por classe. Essas versões são do editor, não versões publicadas nem commits do Git.
    ```bash
    docker exec -it mongo_db mongosh -u admin -p senha_forte_mongo --authenticationDatabase admin ontocube --eval "db.ontology_snapshots.find({}, {version:1, ontology_iri:1})"
    ```
*   **Neo4j** (projeção): grafo da versão publicada de cada ontologia, em duas formas gravadas na mesma transação:
    *   **Projeção semântica** para navegar no Neo4j Browser: `(:Class)`, `SUBCLASS_OF`, `RELATION`, `(:Individual)`, `TYPE_OF`.
    *   **Todas as triplas RDF** (`services/rdf_store.py`), sem perda (restrições, listas, metadados FAIR, atributos): `(:RdfResource {uri})`, `(:RdfBNode)`, `(:RdfLiteral)`, `(s)-[:TRIPLE {graph, p}]->(o)` e um nó `(:OntologyGraph {iri, version, triples})`. O editor 3D carrega a ontologia **direto do Neo4j** a partir delas (Governança → Ontologias → **🗄️ Abrir do Neo4j no editor**). Se o grafo faltar ou estiver defasado (ontologia cadastrada antes desta carga), ele é recarregado a partir da versão oficial na primeira leitura.
    ```cypher
    MATCH (c:Class) WHERE 'http://xmlns.com/foaf/0.1/' IN c.ontologies RETURN c LIMIT 50;
    MATCH (a:Class)-[:SUBCLASS_OF]->(b:Class) RETURN a, b LIMIT 50;
    MATCH (o:OntologyGraph) RETURN o.iri, o.version, o.triples;
    MATCH (s:RdfResource)-[t:TRIPLE {graph: 'http://example.org/armazem'}]->(o) RETURN s, t, o LIMIT 100;
    ```
