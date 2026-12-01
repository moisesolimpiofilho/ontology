# SOP-02 — Revisão de candidatos gerados pelo Agente LLM

**Objetivo:** transformar candidatos de Ontology Learning em alterações revisadas por humanos, sem que nada gerado automaticamente chegue à versão oficial sem validação.

**Quem executa:** o Engenheiro de Conhecimento dispara a ingestão; o agente de Ontology Learning (consumidor do evento `agente.ingestao_solicitada`) gera os candidatos e abre a solicitação; o Especialista de Domínio revisa os candidatos ao fazer os ajustes.

## Execução do agente

1. Abrir **🏛️ Governança → Agente LLM**.
2. Escolher a ontologia, informar a **fonte** (documento, URL, norma) e colar o texto do domínio.
3. Executar. O pedido entra na fila da mensageria (evento `agente.ingestao_solicitada`) e o painel acompanha o trabalho. O agente:
   - extrai candidatos a classes, relações e atributos, com definição e evidência;
   - descarta candidatos semelhantes a entidades existentes ou entre si (**filtragem por similaridade vetorial**);
   - anexa as anotações FAIR (`rdfs:label`, `rdfs:comment`, `dcterms:source`, `dcterms:creator = Agente LLM`);
   - abre automaticamente uma solicitação com origem **automática**.

## Revisão

1. O **Especialista de Domínio** abre a solicitação criada pelo agente e clica em **Iniciar análise**.
2. **Abrir cópia de trabalho no editor** e usar **Aplicar candidatos no editor** para trazer os candidatos aceitos.
3. Remover ou ajustar no editor os candidatos incorretos; completar metadados FAIR quando necessário.
4. Salvar e submeter (SOP-03 cobre a verificação e a aprovação pelo Engenheiro).

## Regras

- O agente nunca altera a versão oficial nem aprova/publica.
- Toda proposta do agente passa pelo raciocinador e pela aprovação do Engenheiro de Conhecimento.
- A ingestão é assíncrona: o pedido entra na fila da mensageria e o painel acompanha o trabalho (WIN-05).
- Cada execução fica registrada no MongoDB (`agent_runs`), com modelo, uso de tokens e candidatos descartados.
