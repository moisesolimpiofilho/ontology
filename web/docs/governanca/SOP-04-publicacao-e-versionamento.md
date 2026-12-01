# SOP-04 — Publicação e versionamento

**Objetivo:** incorporar uma alteração aprovada a uma nova versão oficial, rastreável e documentada.

**Quem executa:** o **agente LLM de publicação** prepara; o **Engenheiro de Conhecimento** revisa e publica. Só propostas **Aprovadas** com o pacote pronto podem ser publicadas.

## 1. Preparação automática (agente de publicação)

Disparada pelo evento `proposta.aprovada` (Redis Stream). O agente:

1. Confere se a versão base ainda é a oficial (se não for, o pacote fica **bloqueado**: o Especialista reabre a proposta sobre a versão atual).
2. Reexecuta o raciocinador sobre a cópia aprovada.
3. Classifica o impacto pelo diff semântico e calcula a versão (`major.minor.patch`):
   - **major**: remoção/renomeação de entidade, alteração de domínio/imagem, remoção de axioma, nova restrição em entidade existente;
   - **minor**: novas entidades, propriedades, triplas e axiomas compatíveis;
   - **patch**: apenas rótulos, comentários e metadados.
4. Pede ao Claude as **notas de versão**: resumo, justificativa do impacto, mudanças em linguagem natural, orientações para quem consome a ontologia e pontos de atenção. Sem `ANTHROPIC_API_KEY`, as notas são geradas sem LLM, a partir do diff.
5. Grava o pacote na proposta e emite `publicacao.preparada` (ou `publicacao.preparacao_falhou`).

## 2. Publicação (Engenheiro de Conhecimento)

1. Abrir a proposta **Aprovada** e conferir o card **Pacote de publicação**.
2. Revisar e, se quiser, **editar as notas de versão**.
3. Clicar em **Publicar nova versão**. O sistema:
   1. preenche `owl:versionInfo`, `owl:versionIRI`, `owl:priorVersion` e `dcterms:license`;
   2. faz o merge do branch `proposta/<id>` na `main`, commita a documentação (com as notas) e cria a tag `vX.Y.Z`;
   3. registra o **Version Log** por conceito (alterações declaradas e inferências materializadas);
   4. atualiza as projeções (MongoDB e Neo4j) e emite `proposta.publicada`.
4. Se a preparação falhar (erro da API, serviço fora do ar), usar **Pedir nova preparação ao agente**.

## Concorrência

Se outra proposta for publicada antes, a versão base fica desatualizada e a publicação é bloqueada. O Especialista usa **Reabrir sobre a versão atual**: a cópia antiga é preservada no branch `proposta/<id>-base-<versão>` e a proposta volta para **Em análise** (precisa de nova verificação e nova aprovação).

## Rastreabilidade

- Versões anteriores ficam disponíveis para consulta e download (tags Git e tabela `ontology_versions`).
- Propostas rejeitadas permanecem no histórico com a justificativa.
- Todos os eventos ficam em `domain_events` e na aba **Eventos e agentes** (WIN-05).
- Consultas temporais sobre o histórico: CDL (WIN-04).
