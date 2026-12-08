/* ==========================================================================
   CAMADA DE GOVERNANÇA (PocGov) — sessão do usuário, painel de governança e
   integração do editor 3D com as propostas (cópia de trabalho por branch Git).

   Não há acesso sem login: o servidor só entrega esta página com sessão válida
   (sem ela, redireciona para /login). Se a sessão expirar, voltamos ao login.
   ========================================================================== */
(function () {
    "use strict";

    const initialMe = window.ONTOCUBE_ME || {};
    const OntoGov = (window.OntoGov = {
        auth: { user: initialMe.user || null, permissions: initialMe.permissions || [] },
        meta: null,
        context: null,       // proposta/versão aberta no editor
        loadedExport: null   // export do editor logo após carregar (base do delta enviado ao servidor)
    });

    const esc = (v) => escapeHtml(v);
    const $ = (id) => document.getElementById(id);
    const can = (perm) => OntoGov.auth.permissions.includes(perm);
    const state = {
        tab: "ontologias", ontologies: [], view: null, filters: { ontology: "", status: "", mine: false },
        pendingEvolution: null  // triplas do arquivo de evolução que o Engenheiro vai anexar a uma solicitação
    };

    const STATUS_CLASS = {
        pendente: "st-pend", em_analise: "st-anal", inconsistente: "st-err", em_validacao: "st-val",
        aguardando_ajustes: "st-warn", aprovada: "st-ok", rejeitada: "st-rej", publicada: "st-pub"
    };
    const EDIT_STATUSES = ["em_analise", "inconsistente", "aguardando_ajustes"];
    // Divisão de papéis vinda do servidor: quem ajusta (Especialista) e quem aprova/publica (Engenheiro)
    const builderRole = () => (OntoGov.meta && OntoGov.meta.builder_role) || "especialista";
    const validatorRole = () => (OntoGov.meta && OntoGov.meta.validator_role) || "engenheiro";

    // ------------------------------------------------------------------
    // API
    // ------------------------------------------------------------------
    async function api(method, path, body) {
        const resp = await fetch(path, {
            method,
            credentials: "same-origin",
            headers: { "Content-Type": "application/json", "X-OntoCube": "1" },
            body: body === undefined ? undefined : JSON.stringify(body)
        });
        const isJson = (resp.headers.get("content-type") || "").includes("json");
        const data = isJson ? await resp.json() : await resp.text();
        if (!resp.ok) {
            const err = new Error((data && data.error) || `Erro ${resp.status}`);
            err.status = resp.status;
            if (resp.status === 401) goToLogin();
            throw err;
        }
        return data;
    }

    function fmtDate(v) {
        if (!v) return "—";
        const d = new Date(v);
        return isNaN(d) ? esc(v) : d.toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" });
    }

    function statusChip(status) {
        const label = (OntoGov.meta && OntoGov.meta.statuses[status]) || status;
        return `<span class="st-chip ${STATUS_CLASS[status] || ""}">${esc(label)}</span>`;
    }

    function shortIri(iri) {
        return esc(localName(iri) || iri);
    }

    // Markdown mínimo (títulos, listas, tabelas, código, negrito) — entrada sempre escapada
    function renderMarkdown(md) {
        const lines = String(md || "").replace(/\r/g, "").split("\n");
        const out = [];
        let i = 0;
        const inline = (t) =>
            esc(t)
                .replace(/`([^`]+)`/g, "<code>$1</code>")
                .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
                .replace(/_([^_]+)_/g, "<em>$1</em>");
        while (i < lines.length) {
            const line = lines[i];
            if (line.startsWith("```")) {
                const buf = [];
                i++;
                while (i < lines.length && !lines[i].startsWith("```")) buf.push(lines[i++]);
                i++;
                out.push(`<pre class="md-code">${esc(buf.join("\n"))}</pre>`);
                continue;
            }
            const h = line.match(/^(#{1,4})\s+(.*)$/);
            if (h) {
                out.push(`<h${h[1].length + 1}>${inline(h[2])}</h${h[1].length + 1}>`);
                i++;
                continue;
            }
            if (line.trim().startsWith("|")) {
                const rows = [];
                while (i < lines.length && lines[i].trim().startsWith("|")) rows.push(lines[i++]);
                const cells = (r) => r.trim().replace(/^\||\|$/g, "").split(/(?<!\\)\|/).map((c) => c.replace(/\\\|/g, "|").trim());
                const body = rows.filter((r, idx) => !(idx === 1 && /^\s*\|?\s*:?-{2,}/.test(r)));
                const [head, ...rest] = body;
                out.push(
                    `<div class="table-scroll"><table class="gov-table"><thead><tr>${cells(head).map((c) => `<th>${inline(c)}</th>`).join("")}</tr></thead><tbody>` +
                        rest.map((r) => `<tr>${cells(r).map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`).join("") +
                        "</tbody></table></div>"
                );
                continue;
            }
            if (/^\s*([-*]|\d+\.)\s+/.test(line)) {
                const ordered = /^\s*\d+\./.test(line);
                const items = [];
                while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i])) {
                    items.push(`<li>${inline(lines[i].replace(/^\s*([-*]|\d+\.)\s+/, ""))}</li>`);
                    i++;
                }
                out.push(ordered ? `<ol>${items.join("")}</ol>` : `<ul>${items.join("")}</ul>`);
                continue;
            }
            if (line.trim()) out.push(`<p>${inline(line)}</p>`);
            i++;
        }
        return `<div class="md">${out.join("")}</div>`;
    }

    // Modal de justificativa/confirmação
    function govPrompt({ title, text, required = false, input = true, okLabel = "Confirmar" }) {
        return new Promise((resolve) => {
            const modal = $("govPromptModal");
            $("govPromptTitle").textContent = title;
            $("govPromptText").textContent = text || "";
            const field = $("govPromptInput");
            field.value = "";
            field.hidden = !input;
            $("govPromptOk").textContent = okLabel;
            modal.classList.add("open");
            if (input) setTimeout(() => field.focus(), 30);
            const done = (value) => {
                modal.classList.remove("open");
                $("govPromptOk").onclick = $("govPromptCancel").onclick = null;
                resolve(value);
            };
            $("govPromptCancel").onclick = () => done(null);
            $("govPromptOk").onclick = () => {
                const v = field.value.trim();
                if (input && required && !v) {
                    field.focus();
                    showToast("Preencha a justificativa.");
                    return;
                }
                done(input ? v : true);
            };
        });
    }

    // ------------------------------------------------------------------
    // Autenticação (obrigatória)
    // ------------------------------------------------------------------
    function goToLogin() {
        window.location.replace("/login");
    }

    async function refreshAuth() {
        let me;
        try {
            me = await api("GET", "/api/auth/me");
        } catch (_) {
            return; // 401 já redireciona para o login; outros erros mantêm a tela como está
        }
        if (!me.user) return goToLogin();
        OntoGov.auth = { user: me.user, permissions: me.permissions || [] };
        renderAuthArea();
    }

    function renderAuthArea() {
        const area = $("authArea");
        const user = OntoGov.auth.user;
        if (user) {
            area.innerHTML = `
              ${bellHtml("btnNotif")}
              <span class="auth-chip" title="${esc(user.display_name)} — ${esc(user.role_label)}">👤
                <span class="auth-name">${esc(user.display_name)}</span>
                <span class="auth-role">${esc(user.role_label)}</span></span>
              <button class="btn btn-sm" id="btnLogout">↩ Sair</button>`;
            $("btnLogout").onclick = logout;
            $("btnNotif").onclick = (e) => toggleNotifPanel(e.currentTarget);
            updateBells();
        } else {
            area.innerHTML = "";
        }
        renderContextBar();
        if ($("govModal").classList.contains("open")) renderGov();
    }

    async function logout() {
        try {
            await api("POST", "/api/auth/logout");
        } catch (_) { /* sessão já expirada */ }
        goToLogin();
    }

    // ------------------------------------------------------------------
    // Contexto do editor (proposta ou versão aberta)
    // ------------------------------------------------------------------
    function renderContextBar() {
        const bar = $("govContextBar");
        const ctx = OntoGov.context;
        if (!ctx || !OntoGov.auth.user) {
            bar.hidden = true;
            bar.innerHTML = "";
            return;
        }
        bar.hidden = false;
        if (ctx.kind === "version") {
            const from = ctx.source === "neo4j" ? ` · carregada do <strong>Neo4j</strong> (${esc(ctx.triples)} triplas)` : "";
            bar.innerHTML = ctx.compareWith ? `
              <span>🔀 <strong>${esc(ctx.ontologyName)}: v${esc(ctx.compareWith)} → v${esc(ctx.version)}</strong> — comparação de versões publicadas</span>
              <button class="btn btn-sm" data-ctx="exit">✕ Fechar contexto</button>` : `
              <span>📖 <strong>${esc(ctx.ontologyName)} v${esc(ctx.version)}</strong>${from} — versão publicada (somente consulta;
                alterações aqui não são salvas)</span>
              <button class="btn btn-sm" data-ctx="exit">✕ Fechar contexto</button>`;
        } else {
            const buttons = [];
            if (ctx.canSave) {
                buttons.push(`<button class="btn btn-sm btn-primary" data-ctx="save">💾 ${ctx.role === validatorRole() ? "Salvar correção" : "Salvar rascunho"}</button>`);
                if (ctx.role === builderRole()) buttons.push(`<button class="btn btn-sm btn-emerald" data-ctx="submit">🛡️ Salvar e submeter</button>`);
            }
            const evoTriples = evolutionTriples(ctx.candidates);
            const llmCands = (ctx.candidates || []).filter((c) => c.kind !== "triple");
            if (evoTriples.length && ctx.canSave && ctx.role === builderRole()) {
                buttons.push(`<button class="btn btn-sm btn-amber" data-ctx="evolution">🧩 Escolher triplas da evolução (${evoTriples.length})</button>`);
            }
            if (llmCands.length && ctx.canSave && ctx.role === builderRole()) {
                buttons.push(`<button class="btn btn-sm btn-amber" data-ctx="candidates">🤖 Aplicar candidatos (${llmCands.length})</button>`);
            }
            buttons.push(`<button class="btn btn-sm" data-ctx="open">📄 Proposta</button>`);
            buttons.push(`<button class="btn btn-sm" data-ctx="exit">✕</button>`);
            bar.innerHTML = `
              <span>📌 <strong>Proposta #${ctx.proposalId}</strong> — ${esc(ctx.title)} ·
                ${esc(ctx.ontologyName)} (base v${esc(ctx.baseVersion)}) · ${statusChip(ctx.status)}
                ${ctx.canSave ? "" : `<em class="ctx-ro">revisão: alterações não serão salvas</em>`}</span>
              <span class="ctx-actions">${buttons.join("")}</span>`;
        }
        bar.querySelectorAll("[data-ctx]").forEach((b) => {
            b.onclick = () => {
                const a = b.dataset.ctx;
                if (a === "save") saveWorkingCopy(false);
                else if (a === "submit") saveWorkingCopy(true);
                else if (a === "candidates") applyCandidatesToEditor(ctx.candidates.filter((c) => c.kind !== "triple"));
                else if (a === "evolution") chooseEvolutionTriples(ctx);
                else if (a === "open") openGov("solicitacoes", { proposalId: ctx.proposalId });
                else if (a === "exit") exitContext();
            };
        });
    }

    function exitContext(silent) {
        if (!OntoGov.context) return;
        const ctx = OntoGov.context;
        OntoGov.context = null;
        OntoGov.loadedExport = null;
        renderContextBar();
        if (!silent) {
            showToast(ctx.kind === "proposal"
                ? `Você saiu do contexto da proposta #${ctx.proposalId}. O editor continua com o conteúdo, mas sem salvar.`
                : "Contexto fechado.");
        }
    }

    OntoGov.onLocalLoad = function (label) {
        if (OntoGov.context) {
            const id = OntoGov.context.proposalId;
            OntoGov.context = null;
            OntoGov.loadedExport = null;
            renderContextBar();
            showToast(id ? `"${label}" carregado localmente: saiu do contexto da proposta #${id}.` : `"${label}" carregado localmente.`);
        }
    };

    function loadIntoEditor(contents) {
        // contents: [{ text, label }] — o primeiro vira v1, os seguintes v2..., com diff entre eles
        initEmptyOntology();
        contents.forEach((c) => parseOWLRDF(c.text, c.label));
        showAllOntologyOnStage();
    }

    async function openVersionInEditor(ontology, version) {
        const text = await api("GET", `/api/ontologies/${ontology.id}/versions/${encodeURIComponent(version)}?format=raw`);
        loadIntoEditor([{ text, label: `${ontology.name} v${version}` }]);
        OntoGov.context = { kind: "version", ontologyId: ontology.id, ontologyName: ontology.name, version };
        OntoGov.loadedExport = null;
        closeGov();
        renderContextBar();
        showToast(`${ontology.name} v${version} aberta no editor.`);
    }

    // Duas versões publicadas lado a lado na linha do tempo do editor: a anterior e a nova, com o diff destacado
    async function compareVersionsInEditor(ontology, prior, version) {
        const get = (v) => api("GET", `/api/ontologies/${ontology.id}/versions/${encodeURIComponent(v)}?format=raw`);
        const [oldText, newText] = await Promise.all([get(prior), get(version)]);
        loadIntoEditor([{ text: oldText, label: `${ontology.name} v${prior}` }, { text: newText, label: `${ontology.name} v${version}` }]);
        OntoGov.context = { kind: "version", ontologyId: ontology.id, ontologyName: ontology.name, version, compareWith: prior };
        OntoGov.loadedExport = null;
        closeGov();
        renderContextBar();
        showToast(`Comparando v${prior} → v${version}: verde = adicionado, amarelo = modificado, vermelho = removido.`);
    }

    // Versão atual lida direto do Neo4j: o servidor remonta a ontologia a partir das triplas do grafo
    async function openNeo4jInEditor(ontology) {
        const r = await api("GET", `/api/ontologies/${ontology.id}/neo4j`);
        loadIntoEditor([{ text: r.content, label: `${ontology.name} v${r.version} (Neo4j)` }]);
        OntoGov.context = {
            kind: "version", source: "neo4j", ontologyId: ontology.id, ontologyName: ontology.name,
            version: r.version, triples: r.triples_read
        };
        OntoGov.loadedExport = null;
        closeGov();
        renderContextBar();
        showToast(`${ontology.name} v${r.version} carregada do Neo4j (${r.triples_read} triplas).`);
    }

    async function openProposalInEditor(p) {
        const user = OntoGov.auth.user;
        const base = await api("GET", `/api/proposals/${p.id}/working-copy?which=base`);
        const contents = [{ text: base, label: `Base v${p.base_version}` }];
        if (p.has_working_copy) {
            const working = await api("GET", `/api/proposals/${p.id}/working-copy?which=working`);
            contents.push({ text: working, label: `Cópia de trabalho #${p.id}` });
        }
        loadIntoEditor(contents);
        const canSave = !!(p.actions && p.actions.salvar_copia && p.actions.salvar_copia.allowed);
        OntoGov.context = {
            kind: "proposal",
            proposalId: p.id,
            title: p.title,
            ontologyId: p.ontology_id,
            ontologyName: p.ontology_name,
            baseVersion: p.base_version,
            status: p.status,
            role: user.role,
            canSave,
            candidates: p.candidates || [],
            source: p.source || ""
        };
        OntoGov.loadedExport = serializeToOWLRDF();
        closeGov();
        renderContextBar();
        showToast(canSave
            ? `Cópia de trabalho da proposta #${p.id} aberta. Edite e use "Salvar" na faixa do palco.`
            : `Proposta #${p.id} aberta para revisão (diff base × cópia de trabalho).`);
    }

    async function saveWorkingCopy(submit) {
        const ctx = OntoGov.context;
        if (!ctx || ctx.kind !== "proposal") return;
        if (!OntoGov.auth.user) return goToLogin();
        const newExport = serializeToOWLRDF();
        try {
            showToast(submit ? "Salvando e executando a verificação automática (raciocinador + FAIR)..." : "Salvando cópia de trabalho...");
            const p = await api("POST", `/api/proposals/${ctx.proposalId}/working-copy`, {
                base_export: OntoGov.loadedExport,
                new_export: newExport,
                submit
            });
            OntoGov.loadedExport = newExport;
            ctx.status = p.status;
            ctx.canSave = !!(p.actions && p.actions.salvar_copia && p.actions.salvar_copia.allowed);
            renderContextBar();
            if (p.status === "inconsistente") {
                showToast("Verificação reprovou a proposta: veja os problemas no relatório.");
                openGov("solicitacoes", { proposalId: p.id });
            } else if (p.status === "em_validacao") {
                showToast(submit || ctx.role === validatorRole()
                    ? "Consistente e com metadados FAIR: proposta em validação."
                    : "Cópia salva.");
                if (submit) openGov("solicitacoes", { proposalId: p.id });
            } else {
                showToast("Cópia de trabalho salva (commit no branch da proposta).");
            }
        } catch (err) {
            showToast("Não foi possível salvar: " + err.message);
        }
    }

    // ------------------------------------------------------------------
    // Arquivo de evolução: o Engenheiro carrega e envia; o Especialista escolhe as triplas
    // ------------------------------------------------------------------
    const evolutionTriples = (cands) => (cands || []).filter((c) => c.kind === "triple");

    // Abre a revisão de triplas (✨ Triplas) com as triplas anexadas à solicitação, todas marcadas:
    // o Especialista desmarca as que não fazem sentido e aplica na cópia de trabalho.
    function chooseEvolutionTriples(ctx) {
        evoDefaults = { source: ctx.source || `Solicitação #${ctx.proposalId}` };
        openEvolutionModal(evolutionTriples(ctx.candidates).map((c) => ({ enabled: true, role: c.role, s: c.s, p: c.p, o: c.o })));
        showToast("Desmarque as triplas que não fazem sentido e aplique as demais na cópia de trabalho.");
    }

    OntoGov.onEvoModalOpen = function () {
        const btn = $("btnSendEvo");
        const user = OntoGov.auth.user;
        const ctx = OntoGov.context;
        const show = !!user && user.role === validatorRole() && can("solicitar_alteracao") && !(ctx && ctx.kind === "proposal");
        btn.style.display = show ? "" : "none";
    };

    async function sendEvolutionToSpecialist() {
        const rows = evoRows.filter((r) => r.enabled && r.s && r.p && r.o);
        if (!rows.length) return showToast("Nenhuma tripla ativa para enviar.");
        const ctx = OntoGov.context;
        state.pendingEvolution = {
            rows: rows.map((r) => ({ role: r.role, s: r.s, p: r.p, o: r.o })),
            meta: evoFileMeta || {},
            source: evoDefaults.source || ""
        };
        document.getElementById("evoModal").classList.remove("open");
        try {
            await ensureMeta();
            await loadOntologies();
        } catch (_) { /* o formulário mostra o erro ao registrar */ }
        openGov("solicitacoes", { newProposal: ctx && ctx.ontologyId ? ctx.ontologyId : "" });
    }

    function evolutionTableHtml(rows, title) {
        const roles = {
            tbox_rel: "Relação", tbox_sub: "Hierarquia", tbox_disj: "Disjunção", tbox_data: "Atributo",
            abox_type: "Instância", abox_rel: "Relação (A-BOX)", abox_data: "Valor", meta: "Metadado FAIR"
        };
        return `
          <details class="gov-details" open><summary>${title} (${rows.length})</summary>
          <div class="table-scroll evo-attached"><table class="gov-table">
            <thead><tr><th>Papel</th><th>Sujeito</th><th>Predicado</th><th>Objeto</th></tr></thead>
            <tbody>${rows.map((r) => `<tr><td>${esc(roles[r.role] || r.role)}</td><td><code>${esc(r.s)}</code></td>
              <td><code>${esc(r.p)}</code></td><td class="small">${esc(r.o)}</td></tr>`).join("")}</tbody>
          </table></div></details>`;
    }

    function applyCandidatesToEditor(candidates) {
        if (!candidates || !candidates.length) return;
        ensureOwlThing();
        const mkClass = (id, extra = {}) => {
            if (!ontology.classes.has(id)) {
                ontology.classes.set(id, {
                    id, iri: "", label: id, comment: "", source: "", creator: "",
                    parents: new Set(["owl:Thing"]), disjointWith: new Set(),
                    color: pickColor(ontology.classes.size), expanded: true, hidden: false,
                    x: 0, y: 0, z: 0, cellW: 215, cellD: 100
                });
            }
            Object.assign(ontology.classes.get(id), extra);
            return ontology.classes.get(id);
        };
        const fair = (c) => ({
            label: c.label || c.name,
            comment: (c.fair && c.fair["rdfs:comment"]) || c.definition || "",
            source: (c.fair && c.fair["dcterms:source"]) || "",
            creator: (c.fair && c.fair["dcterms:creator"]) || "Agente LLM (OntoCube)"
        });
        let n = 0;
        for (const c of candidates.filter((x) => x.kind === "class")) {
            mkClass(c.name, fair(c));
            n++;
        }
        for (const c of candidates.filter((x) => x.kind === "class")) {
            const cls = ontology.classes.get(c.name);
            if (c.parent && c.parent !== "owl:Thing") {
                mkClass(c.parent);
                cls.parents = new Set([c.parent]);
                ontology.classes.get(c.parent).expanded = true;
            }
        }
        for (const c of candidates.filter((x) => x.kind === "object_property")) {
            mkClass(c.domain);
            mkClass(c.range);
            ontology.objProps.set(c.name, {
                id: c.name, iri: "", ...fair(c), domain: c.domain, range: c.range, inverseOf: "",
                functional: false, symmetric: false, transitive: false, irreflexive: false, asymmetric: false
            });
            n++;
        }
        for (const c of candidates.filter((x) => x.kind === "datatype_property")) {
            mkClass(c.domain);
            ontology.dataProps.set(c.name, {
                id: c.name, iri: "", ...fair(c), domain: c.domain, range: c.datatype || "xsd:string", functional: false
            });
            n++;
        }
        createVersionSnapshot(`Candidatos do Agente LLM (${n})`);
        refreshAllUI();
        showAllOntologyOnStage();
        showToast(`${n} candidato(s) aplicados no editor. Revise, ajuste e salve a cópia de trabalho.`);
    }

    // ------------------------------------------------------------------
    // Notificações (sino): cada passagem de bola entre os papéis avisa quem precisa agir
    // ------------------------------------------------------------------
    const NOTIF_POLL_MS = 10000;
    const NOTIF_ICONS = {
        nova_solicitacao: "📝", em_analise: "🔧", aguardando_validacao: "⏳", triplas_corrigidas: "✏️",
        inconsistente: "⚠️", ajustes_solicitados: "↩️", aprovada: "✅", rejeitada: "⛔",
        pronta_para_publicar: "📦", preparacao_falhou: "⚠️", publicada: "🚀", comentario: "💬",
        candidatos_gerados: "🤖", ingestao_falhou: "⚠️"
    };
    const notif = { unread: 0, items: [], newestId: null, anchor: null };

    function bellHtml(id) {
        return `<button class="btn btn-sm notif-bell" id="${id}" type="button" title="Notificações">🔔<span class="notif-badge" hidden></span></button>`;
    }

    function updateBells() {
        document.querySelectorAll(".notif-bell").forEach((bell) => {
            bell.classList.toggle("has-unread", notif.unread > 0);
            const badge = bell.querySelector(".notif-badge");
            badge.hidden = !notif.unread;
            badge.textContent = notif.unread > 99 ? "99+" : String(notif.unread);
        });
    }

    function timeAgo(v) {
        const min = Math.round((Date.now() - new Date(v).getTime()) / 60000);
        if (min < 1) return "agora";
        if (min < 60) return `há ${min} min`;
        if (min < 24 * 60) return `há ${Math.round(min / 60)} h`;
        return fmtDate(v);
    }

    function applyNotifications(data, announce) {
        const previousNewest = notif.newestId;
        notif.unread = data.unread;
        notif.items = data.items || [];
        const newest = notif.items.length ? notif.items[0].id : 0;
        if (previousNewest === null) {
            // Primeira carga da página: um aviso-resumo em vez de um toast por item antigo
            if (announce && notif.unread) showToast(`🔔 Você tem ${notif.unread} notificação(ões) não lida(s).`);
        } else if (announce) {
            notif.items.filter((n) => n.id > previousNewest && !n.read_at).slice(0, 3).reverse()
                .forEach((n) => showToast(`${NOTIF_ICONS[n.kind] || "🔔"} ${n.title}`));
        }
        notif.newestId = Math.max(newest, previousNewest || 0);
        updateBells();
        if (!$("notifPanel").hidden) renderNotifPanel();
    }

    async function loadNotifications(announce = true) {
        if (!OntoGov.auth.user) return;
        try {
            applyNotifications(await api("GET", "/api/notifications"), announce);
        } catch (_) { /* 401 já leva ao login; falha de rede: tenta de novo no próximo ciclo */ }
    }

    function renderNotifPanel() {
        const panel = $("notifPanel");
        const items = notif.items.map((n) => `
              <button class="notif-item${n.read_at ? "" : " unread"}" data-notif="${n.id}" type="button">
                <span class="notif-icon">${NOTIF_ICONS[n.kind] || "🔔"}</span>
                <span class="notif-text">
                  <span class="notif-title">${esc(n.title)}</span>
                  ${n.body ? `<span class="notif-body">${esc(n.body)}</span>` : ""}
                  <span class="notif-meta">${timeAgo(n.created_at)}${n.proposal_status ? ` · ${statusChip(n.proposal_status)}` : ""}</span>
                </span>
              </button>`).join("");
        panel.innerHTML = `
          <div class="notif-head">
            <strong>🔔 Notificações</strong>
            ${notif.unread ? `<button class="btn btn-sm" id="notifReadAll" type="button">Marcar todas como lidas</button>` : ""}
          </div>
          <div class="notif-list">${items || `<div class="notif-empty">Nenhuma notificação por enquanto.</div>`}</div>`;
        const readAll = $("notifReadAll");
        if (readAll) readAll.onclick = async () => applyNotifications(await api("POST", "/api/notifications/read-all"), false);
        panel.querySelectorAll("[data-notif]").forEach((el) => (el.onclick = () => openNotification(+el.dataset.notif)));
    }

    async function openNotification(id) {
        const n = notif.items.find((x) => x.id === id);
        if (!n) return;
        if (!n.read_at) {
            try {
                applyNotifications(await api("POST", `/api/notifications/${id}/read`), false);
            } catch (_) { /* segue para a solicitação mesmo assim */ }
        }
        closeNotifPanel();
        if (n.proposal_id) openGov("solicitacoes", { proposalId: n.proposal_id });
        else openGov("agente");
    }

    function positionNotifPanel() {
        const panel = $("notifPanel");
        if (!notif.anchor || panel.hidden) return;
        const r = notif.anchor.getBoundingClientRect();
        panel.style.top = `${Math.round(r.bottom + 6)}px`;
        panel.style.right = `${Math.max(8, Math.round(window.innerWidth - r.right))}px`;
    }

    function toggleNotifPanel(anchor) {
        const panel = $("notifPanel");
        if (!panel.hidden && notif.anchor === anchor) return closeNotifPanel();
        notif.anchor = anchor;
        panel.hidden = false;
        renderNotifPanel();
        positionNotifPanel();
        loadNotifications(false);
    }

    function closeNotifPanel() {
        $("notifPanel").hidden = true;
    }

    // ------------------------------------------------------------------
    // Painel de governança
    // ------------------------------------------------------------------
    function openGov(tab, view) {
        if (tab) state.tab = tab;
        state.view = view || null;
        $("govModal").classList.add("open");
        renderGov();
    }

    function closeGov() {
        $("govModal").classList.remove("open");
    }

    async function ensureMeta() {
        if (!OntoGov.meta) OntoGov.meta = await api("GET", "/api/governance/meta");
        return OntoGov.meta;
    }

    async function loadOntologies() {
        state.ontologies = await api("GET", "/api/ontologies");
        return state.ontologies;
    }

    function ontologyOptions(selected, includeAll) {
        return (includeAll ? `<option value="">Todas as ontologias</option>` : "") +
            state.ontologies.map((o) => `<option value="${o.id}" ${String(selected) === String(o.id) ? "selected" : ""}>${esc(o.name)} (v${esc(o.current_version)})</option>`).join("");
    }

    async function renderGov() {
        const body = $("govBody");
        document.querySelectorAll("[data-gov-tab]").forEach((b) => b.classList.toggle("active", b.dataset.govTab === state.tab));
        const user = OntoGov.auth.user;
        $("govSubtitle").textContent = user ? `${user.display_name} — ${user.role_label}` : "";
        // O painel cobre a barra superior: oferece "Sair" aqui também
        $("btnGovLogout").hidden = !user;
        try {
            await ensureMeta();
        } catch (err) {
            body.innerHTML = `<div class="gov-error">${esc(err.message)}</div>`;
            return;
        }
        if (!user) {
            body.innerHTML = `<div class="gov-loading">Carregando sessão…</div>`;
            return;
        }
        body.innerHTML = `<div class="gov-loading">Carregando…</div>`;
        try {
            if (state.tab !== "papeis") await loadOntologies();
            const renderers = {
                ontologias: renderOntologiesTab,
                solicitacoes: renderProposalsTab,
                validacao: renderValidationTab,
                historico: renderHistoryTab,
                agente: renderAgentTab,
                procedimentos: renderSopTab,
                eventos: renderEventsTab,
                papeis: renderRolesTab
            };
            await renderers[state.tab](body);
        } catch (err) {
            body.innerHTML = `<div class="gov-error">${esc(err.message)}</div>`;
        }
    }

    // ---------- Aba: Ontologias ----------
    async function renderOntologiesTab(body) {
        const v = state.view;
        if (v && v.versionsOf) return renderVersions(body, v.versionsOf);
        if (v && v.gitOf) return renderGitLog(body, v.gitOf);
        if (v && v.doc) return renderVersionDoc(body, v.doc.ontology, v.doc.version);

        const cards = state.ontologies.map((o) => `
          <div class="gov-card">
            <div class="gov-card-head">
              <div><strong>${esc(o.name)}</strong> <span class="badge-pill">v${esc(o.current_version)}</span></div>
              <span class="gov-muted">${esc(o.license)}</span>
            </div>
            <div class="gov-muted mono">${esc(o.iri)}</div>
            ${o.description ? `<p>${esc(o.description)}</p>` : ""}
            <div class="gov-muted">${o.open_proposals} proposta(s) em aberto · cadastrada por ${esc(o.created_by_name || "—")} em ${fmtDate(o.created_at)}</div>
            <div class="form-row wrap">
              <button class="btn btn-sm btn-primary" data-open-onto="${o.id}" title="Lê todas as triplas da versão atual no Neo4j e abre no editor 3D">🗄️ Abrir do Neo4j no editor</button>
              <button class="btn btn-sm" data-versions="${o.id}">🕒 Versões</button>
              <button class="btn btn-sm" data-git="${o.id}">🌿 Histórico Git</button>
              <button class="btn btn-sm" data-new-prop="${o.id}">📝 Solicitar alteração</button>
            </div>
          </div>`).join("");

        body.innerHTML = `
          <div class="gov-toolbar">
            <span class="gov-muted">${state.ontologies.length} ontologia(s) governada(s)</span>
            ${can("cadastrar_ontologia") ? `<button class="btn btn-sm btn-emerald" id="btnShowRegister">➕ Cadastrar ontologia</button>` : ""}
          </div>
          <div id="registerBox" hidden></div>
          ${cards || `<div class="gov-empty"><p>Nenhuma ontologia cadastrada ainda.${can("cadastrar_ontologia") ? " Cadastre a primeira a partir do editor ou de um arquivo .owl." : ""}</p></div>`}`;

        const reg = $("btnShowRegister");
        if (reg) reg.onclick = () => showRegisterForm($("registerBox"));
        body.querySelectorAll("[data-open-onto]").forEach((b) => (b.onclick = async () => {
            const o = state.ontologies.find((x) => String(x.id) === b.dataset.openOnto);
            try { await openNeo4jInEditor(o); } catch (e) { showToast(e.message); }
        }));
        body.querySelectorAll("[data-versions]").forEach((b) => (b.onclick = () => { state.view = { versionsOf: +b.dataset.versions }; renderGov(); }));
        body.querySelectorAll("[data-git]").forEach((b) => (b.onclick = () => { state.view = { gitOf: +b.dataset.git }; renderGov(); }));
        body.querySelectorAll("[data-new-prop]").forEach((b) => (b.onclick = () => openGov("solicitacoes", { newProposal: +b.dataset.newProp })));
    }

    function showRegisterForm(box) {
        box.hidden = false;
        const editorHasContent = ontology.classes.size > 1 || ontology.objProps.size > 0;
        box.innerHTML = `
          <div class="gov-card">
            <div class="gov-card-head"><strong>Cadastrar ontologia (versão inicial 1.0.0)</strong></div>
            <div class="gov-grid">
              <label>Nome<input class="input" id="regOntoName" placeholder="Ex.: Ontologia do RADIAR" /></label>
              <label>IRI<input class="input" id="regOntoIri" placeholder="http://exemplo.org/minha-ontologia (vazio: usa o owl:Ontology do conteúdo)" /></label>
              <label class="span2">Descrição<input class="input" id="regOntoDesc" /></label>
              <label>Licença (dcterms:license)
                <select class="select" id="regOntoLicense">
                  ${Object.entries(OntoGov.meta.licenses).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}
                </select></label>
              <label>Conteúdo inicial
                <select class="select" id="regOntoSource">
                  <option value="editor" ${editorHasContent ? "selected" : ""}>Ontologia atual do editor</option>
                  <option value="file">Arquivo .owl/.rdf</option>
                  <option value="empty" ${editorHasContent ? "" : "selected"}>Vazia</option>
                </select></label>
              <label class="span2" id="regOntoFileWrap" hidden>Arquivo<input type="file" class="input" id="regOntoFile" accept=".owl,.rdf,.xml,.rdfs" /></label>
            </div>
            <p class="gov-hint">O cadastro cria o repositório Git da ontologia (branch main + tag v1.0.0), preenche os metadados
              obrigatórios (versionInfo, versionIRI, license) e executa o raciocinador na linha de base.</p>
            <div class="form-row"><button class="btn btn-emerald btn-sm" id="btnRegisterOnto">Cadastrar</button>
              <button class="btn btn-sm" id="btnCancelRegister">Cancelar</button></div>
          </div>`;
        $("regOntoSource").onchange = (e) => ($("regOntoFileWrap").hidden = e.target.value !== "file");
        $("regOntoFileWrap").hidden = $("regOntoSource").value !== "file";
        $("btnCancelRegister").onclick = () => { box.hidden = true; };
        $("btnRegisterOnto").onclick = async () => {
            const src = $("regOntoSource").value;
            let content = null;
            if (src === "editor") content = serializeToOWLRDF();
            if (src === "file") {
                const f = $("regOntoFile").files[0];
                if (!f) return showToast("Escolha o arquivo.");
                content = await f.text();
            }
            const btn = $("btnRegisterOnto");
            btn.disabled = true;
            btn.textContent = "Cadastrando (raciocinador em execução)…";
            try {
                const o = await api("POST", "/api/ontologies", {
                    name: $("regOntoName").value, iri: $("regOntoIri").value, description: $("regOntoDesc").value,
                    license: $("regOntoLicense").value, content
                });
                showToast(`Ontologia "${o.name}" cadastrada (v${o.current_version}; raciocinador: ${o.reasoner.status}).`);
                renderGov();
            } catch (e) {
                showToast(e.message);
                btn.disabled = false;
                btn.textContent = "Cadastrar";
            }
        };
    }

    async function renderVersions(body, ontologyId) {
        const o = await api("GET", `/api/ontologies/${ontologyId}`);
        body.innerHTML = `
          <div class="gov-toolbar"><button class="btn btn-sm" id="govBack">← Ontologias</button>
            <strong>${esc(o.name)} — versões publicadas</strong></div>
          <div class="table-scroll"><table class="gov-table">
            <thead><tr><th>Versão</th><th>Anterior</th><th>Mudança</th><th>Publicada</th><th>Publicador</th><th>Aprovador</th><th>Proposta</th><th>Raciocinador</th><th></th></tr></thead>
            <tbody>${o.versions.map((v) => `
              <tr>
                <td><strong>${esc(v.version)}</strong> <span class="gov-muted mono">${esc(v.git_tag || "")}</span></td>
                <td>${esc(v.prior_version || "—")}</td>
                <td><span class="impact impact-${esc(v.impact)}">${esc(v.impact)}</span></td>
                <td>${fmtDate(v.published_at)}</td>
                <td>${esc(v.publisher || "—")}</td>
                <td>${esc(v.approver || "—")}</td>
                <td>${v.proposal_id ? `<a href="#" data-prop="${v.proposal_id}">#${v.proposal_id}</a>` : "—"}</td>
                <td>${esc(v.reasoner_status || "—")} · ${v.inferred_count} inf.</td>
                <td class="nowrap">
                  <button class="btn btn-sm" data-open-ver="${esc(v.version)}">🌐 Editor</button>
                  ${v.prior_version ? `<button class="btn btn-sm" data-compare="${esc(v.version)}" data-prior="${esc(v.prior_version)}"
                    title="Abre a versão anterior e esta no editor 3D, com o diff destacado">🔀 Comparar com v${esc(v.prior_version)}</button>` : ""}
                  <button class="btn btn-sm" data-doc="${esc(v.version)}">📄 Doc</button>
                  ${can("exportar_ontologia") ? `<a class="btn btn-sm" href="/api/ontologies/${o.id}/versions/${encodeURIComponent(v.version)}?format=owl">⬇ .owl</a>` : ""}
                </td>
              </tr>`).join("")}</tbody></table></div>`;
        $("govBack").onclick = () => { state.view = null; renderGov(); };
        body.querySelectorAll("[data-open-ver]").forEach((b) => (b.onclick = () => openVersionInEditor(o, b.dataset.openVer).catch((e) => showToast(e.message))));
        body.querySelectorAll("[data-compare]").forEach((b) => (b.onclick = () =>
            compareVersionsInEditor(o, b.dataset.prior, b.dataset.compare).catch((e) => showToast(e.message))));
        body.querySelectorAll("[data-doc]").forEach((b) => (b.onclick = () => { state.view = { doc: { ontology: o, version: b.dataset.doc } }; renderGov(); }));
        body.querySelectorAll("[data-prop]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); openGov("solicitacoes", { proposalId: +a.dataset.prop }); }));
    }

    async function renderVersionDoc(body, o, version) {
        const v = await api("GET", `/api/ontologies/${o.id}/versions/${encodeURIComponent(version)}`);
        body.innerHTML = `
          <div class="gov-toolbar"><button class="btn btn-sm" id="govBack">← Versões</button>
            <strong>Documentação — ${esc(o.name)} v${esc(version)}</strong></div>
          ${renderMarkdown(v.documentation || "_Sem documentação._")}
          ${v.inferred_count ? `<details class="gov-details"><summary>Inferências materializadas (${v.inferred_count})</summary>
            ${triplesTable(v.inferred)}</details>` : ""}`;
        $("govBack").onclick = () => { state.view = { versionsOf: o.id }; renderGov(); };
    }

    async function renderGitLog(body, ontologyId) {
        const o = state.ontologies.find((x) => x.id === ontologyId);
        const g = await api("GET", `/api/ontologies/${ontologyId}/git-log`);
        body.innerHTML = `
          <div class="gov-toolbar"><button class="btn btn-sm" id="govBack">← Ontologias</button>
            <strong>${esc(o ? o.name : "")} — repositório Git</strong>
            <span class="gov-muted">tags: ${g.tags.map((t) => `<code>${esc(t)}</code>`).join(" ") || "—"}</span></div>
          <div class="table-scroll"><table class="gov-table">
            <thead><tr><th>Commit</th><th>Mensagem</th><th>Autor</th><th>Data</th><th>Refs</th></tr></thead>
            <tbody>${g.log.map((c) => `<tr><td class="mono">${esc(c.sha.slice(0, 8))}</td><td>${esc(c.subject)}</td>
              <td>${esc(c.author)}</td><td>${fmtDate(c.date)}</td><td class="mono">${esc(c.refs)}</td></tr>`).join("")}</tbody>
          </table></div>`;
        $("govBack").onclick = () => { state.view = null; renderGov(); };
    }

    function triplesTable(triples) {
        if (!triples || !triples.length) return `<div class="gov-muted">—</div>`;
        return `<div class="table-scroll"><table class="gov-table mono small"><tbody>${triples.map((t) =>
            `<tr>${t.map((x) => `<td title="${esc(x)}">${shortIri(String(x).replace(/^<|>$/g, ""))}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
    }

    // ---------- Aba: Solicitações ----------
    async function renderProposalsTab(body) {
        const v = state.view;
        if (v && v.proposalId) return renderProposalDetail(body, v.proposalId);
        if (v && v.newProposal !== undefined) return renderNewProposal(body, v.newProposal);
        return renderProposalList(body, {});
    }

    async function renderProposalList(body, opts) {
        const f = state.filters;
        const status = opts.status || f.status;
        const qs = new URLSearchParams();
        if (f.ontology) qs.set("ontology_id", f.ontology);
        if (status) qs.set("status", status);
        if (f.mine && !opts.status) qs.set("mine", "1");
        const rows = await api("GET", `/api/proposals?${qs}`);
        const statuses = OntoGov.meta.statuses;
        body.innerHTML = `
          ${opts.intro || ""}
          <div class="gov-toolbar">
            <select class="select" id="fOnto">${ontologyOptions(f.ontology, true)}</select>
            ${opts.status ? "" : `<select class="select" id="fStatus"><option value="">Todos os status</option>
              ${Object.entries(statuses).map(([k, l]) => `<option value="${k}" ${f.status === k ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>
              <label class="gov-check"><input type="checkbox" id="fMine" ${f.mine ? "checked" : ""}/> Minhas</label>`}
            <span class="spacer"></span>
            ${can("solicitar_alteracao") && !opts.status ? `<button class="btn btn-sm btn-emerald" id="btnNewProposal">➕ Nova solicitação</button>` : ""}
          </div>
          ${rows.length ? `<div class="table-scroll"><table class="gov-table clickable">
            <thead><tr><th>#</th><th>Título</th><th>Ontologia</th><th>Status</th><th>Origem</th><th>Solicitante</th><th>Responsável</th><th>Verificação</th><th>Atualizada</th></tr></thead>
            <tbody>${rows.map((p) => `
              <tr data-pid="${p.id}">
                <td>${p.id}</td>
                <td>${esc(p.title)}${p.candidates_count ? ` <span class="badge-pill">🤖 ${p.candidates_count}</span>` : ""}${p.evolution_count ? ` <span class="badge-pill" title="Triplas do arquivo de evolução">📎 ${p.evolution_count}</span>` : ""}</td>
                <td>${esc(p.ontology_name)}</td>
                <td>${statusChip(p.status)}</td>
                <td>${p.origin === "automatica" ? "🤖 automática" : "👤 humana"}</td>
                <td>${esc(p.requester_name)}</td>
                <td>${esc(p.assignee_name || "—")}</td>
                <td>${p.check_ok === true ? "✅" : p.check_ok === false ? "❌" : "—"}</td>
                <td>${fmtDate(p.updated_at)}</td>
              </tr>`).join("")}</tbody></table></div>`
            : `<div class="gov-empty"><p>Nenhuma solicitação encontrada.</p></div>`}`;
        $("fOnto").onchange = (e) => { f.ontology = e.target.value; renderGov(); };
        if ($("fStatus")) $("fStatus").onchange = (e) => { f.status = e.target.value; renderGov(); };
        if ($("fMine")) $("fMine").onchange = (e) => { f.mine = e.target.checked; renderGov(); };
        if ($("btnNewProposal")) $("btnNewProposal").onclick = () => { state.view = { newProposal: f.ontology || "" }; renderGov(); };
        body.querySelectorAll("[data-pid]").forEach((tr) => (tr.onclick = () => openGov("solicitacoes", { proposalId: +tr.dataset.pid })));
    }

    function renderNewProposal(body, ontologyId) {
        const evo = state.pendingEvolution;
        if (!state.ontologies.length) {
            body.innerHTML = `<div class="gov-empty"><p>Cadastre uma ontologia antes de abrir solicitações.</p></div>`;
            return;
        }
        body.innerHTML = `
          <div class="gov-toolbar"><button class="btn btn-sm" id="govBack">← Solicitações</button><strong>Nova solicitação de alteração</strong></div>
          <div class="gov-card">
            <div class="gov-grid">
              <label>Ontologia<select class="select" id="npOnto">${ontologyOptions(ontologyId, false)}</select></label>
              <label>Título<input class="input" id="npTitle" placeholder="Ex.: Incluir a classe Professor" /></label>
              <label class="span2">Descrição da necessidade *<textarea class="textarea" id="npDesc" rows="3"></textarea></label>
              <label class="span2">Justificativa *<textarea class="textarea" id="npJust" rows="3"></textarea></label>
              <label>Elementos afetados (separados por vírgula)<input class="input" id="npAffected" placeholder="Professor, leciona" /></label>
              <label>Fonte do conhecimento (dcterms:source)<input class="input" id="npSource" placeholder="Documento, norma ou URL" /></label>
              <label class="span2">Evidência<textarea class="textarea" id="npEvidence" rows="2"></textarea></label>
            </div>
            ${evo ? `<div class="gov-evo-attach">📎 <strong>${evo.rows.length} tripla(s) do arquivo de evolução</strong> serão anexadas.
                O ${esc(OntoGov.meta ? OntoGov.meta.roles[builderRole()] : "Especialista de Domínio")} escolhe as que fazem sentido.
                <button class="btn btn-sm" id="npDropEvo">Remover anexo</button></div>
              ${evolutionTableHtml(evo.rows, "Triplas anexadas")}` : ""}
            <p class="gov-hint">Solicitante, origem (humana) e data são registrados automaticamente. A solicitação entra como <strong>Pendente</strong>.</p>
            <div class="form-row"><button class="btn btn-emerald btn-sm" id="npSubmit">Registrar solicitação</button></div>
          </div>`;
        if (evo) {
            const m = evo.meta || {};
            const newTerms = [...new Set(evo.rows.filter((r) => r.role !== "meta").map((r) => r.s))];
            $("npTitle").value = m.title || "Evolução da ontologia (arquivo de triplas)";
            $("npDesc").value = m.description || `Avaliar ${evo.rows.length} triplas de evolução da ontologia.`;
            $("npJust").value = m.justification || "";
            $("npSource").value = evo.source || "";
            $("npAffected").value = newTerms.join(", ");
            $("npEvidence").value = `${evo.rows.length} tripla(s) anexadas a partir do arquivo de evolução.`;
            $("npDropEvo").onclick = () => { state.pendingEvolution = null; renderNewProposal(body, $("npOnto").value); };
        }
        $("govBack").onclick = () => { state.view = null; renderGov(); };
        $("npSubmit").onclick = async () => {
            try {
                const p = await api("POST", "/api/proposals", {
                    ontology_id: +$("npOnto").value, title: $("npTitle").value, description: $("npDesc").value,
                    justification: $("npJust").value, affected_elements: $("npAffected").value,
                    source: $("npSource").value, evidence: $("npEvidence").value,
                    evolution_triples: evo ? evo.rows : undefined
                });
                state.pendingEvolution = null;
                showToast(evo ? `Solicitação #${p.id} registrada com ${evo.rows.length} triplas. O Especialista de Domínio foi notificado.`
                    : `Solicitação #${p.id} registrada.`);
                openGov("solicitacoes", { proposalId: p.id });
            } catch (e) {
                showToast(e.message);
            }
        };
    }

    function reportHtml(p) {
        const r = p.check_report;
        if (!r) return `<div class="gov-muted">Ainda não verificada.</div>`;
        const rs = r.reasoner || {};
        const fair = r.fair || {};
        const stale = r.working_commit && p.working_commit && r.working_commit !== p.working_commit;
        return `
          <div class="report ${r.ok ? "report-ok" : "report-bad"}">
            <div><strong>${r.ok ? "✅ Aprovada na verificação automática" : "❌ Reprovada na verificação automática"}</strong>
              · impacto <span class="impact impact-${esc(r.impact)}">${esc(r.impact)}</span>
              · ${fmtDate(r.checked_at)}${stale ? ` · <em>a cópia mudou depois desta verificação</em>` : ""}</div>
            ${(r.problems || []).length ? `<ul>${r.problems.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
          </div>
          <div class="gov-two">
            <div class="gov-card">
              <div class="gov-card-head"><strong>Raciocinador</strong><span class="gov-muted">${esc(rs.reasoner || "")}</span></div>
              <div>Status: <strong>${esc(rs.status)}</strong> — ${esc(rs.message || "")} ${rs.duration_s ? `(${rs.duration_s}s)` : ""}</div>
              ${(rs.unsatisfiable || []).length ? `<div>Classes insatisfatíveis: ${rs.unsatisfiable.map((c) => `<code>${shortIri(c)}</code>`).join(", ")}</div>` : ""}
              <details class="gov-details"><summary>Inferências (${rs.inferred_count || 0})</summary>${triplesTable(rs.inferred)}</details>
            </div>
            <div class="gov-card">
              <div class="gov-card-head"><strong>Metadados FAIR</strong><span class="gov-muted">${esc((fair.required || []).join(", "))}</span></div>
              ${fair.ok ? `<div>✅ ${fair.checked} elemento(s) novo(s)/alterado(s) com metadados completos.</div>`
                : `<ul>${(fair.errors || []).map((e) => `<li><code>${shortIri(e.concept)}</code>: falta ${esc(e.missing.join(", "))}</li>`).join("")}</ul>`}
              ${fair.legacy_missing_count ? `<div class="gov-muted">Aviso: ${fair.legacy_missing_count} elemento(s) não alterados sem metadados completos.</div>` : ""}
            </div>
          </div>`;
    }

    function diffHtml(diff) {
        if (!diff || !diff.concepts) return "";
        return `
          <details class="gov-details" open><summary>Diff semântico em relação à base (${diff.concepts.length} conceito(s);
            +${diff.counts.triples_added} / -${diff.counts.triples_removed} triplas)</summary>
          <div class="table-scroll"><table class="gov-table">
            <thead><tr><th>Conceito</th><th>Mudança</th><th>Impacto</th><th>Motivos</th></tr></thead>
            <tbody>${diff.concepts.map((c) => `<tr><td title="${esc(c.concept)}"><code>${shortIri(c.concept)}</code></td>
              <td>${esc(c.change_type)}</td><td><span class="impact impact-${esc(c.impact)}">${esc(c.impact)}</span></td>
              <td>${esc(c.reasons.join("; "))}</td></tr>`).join("")}</tbody></table></div></details>`;
    }

    function candidatesHtml(cands) {
        const triples = evolutionTriples(cands);
        cands = (cands || []).filter((c) => c.kind !== "triple");
        const evo = triples.length ? evolutionTableHtml(triples, "📎 Triplas do arquivo de evolução") : "";
        if (!cands.length) return evo;
        return evo + llmCandidatesHtml(cands);
    }

    function llmCandidatesHtml(cands) {
        const kinds = { class: "Classe", object_property: "Relação", datatype_property: "Atributo" };
        return `
          <details class="gov-details" open><summary>🤖 Candidatos do Agente LLM (${cands.length})</summary>
          <div class="table-scroll"><table class="gov-table">
            <thead><tr><th>Tipo</th><th>Nome</th><th>Rótulo</th><th>Definição</th><th>Tripla</th><th>Evidência</th><th>Sim.</th></tr></thead>
            <tbody>${cands.map((c) => `<tr><td>${kinds[c.kind] || esc(c.kind)}</td><td><code>${esc(c.name)}</code></td>
              <td>${esc(c.label)}</td><td>${esc(c.definition)}</td><td class="mono small">${esc((c.triple || []).join(" · "))}</td>
              <td class="small">${esc(c.evidence)}</td><td>${c.similarity != null ? esc(c.similarity) : "—"}</td></tr>`).join("")}</tbody>
          </table></div></details>`;
    }

    async function renderProposalDetail(body, pid) {
        const p = await api("GET", `/api/proposals/${pid}`);
        const a = p.actions || {};
        const user = OntoGov.auth.user;
        const btn = (key, label, cls = "") => (a[key] && a[key].allowed ? `<button class="btn btn-sm ${cls}" data-act="${key}">${label}</button>` : "");
        const editable = a.salvar_copia && a.salvar_copia.allowed;
        const canOpen = p.base_version && p.status !== "pendente";
        const reopen = p.base_outdated && user.role === builderRole() && p.assignee_id === user.id && !["publicada", "rejeitada"].includes(p.status);

        body.innerHTML = `
          <div class="gov-toolbar"><button class="btn btn-sm" id="govBack">← Solicitações</button>
            <strong>#${p.id} — ${esc(p.title)}</strong> ${statusChip(p.status)}
            <span class="badge-pill">${p.origin === "automatica" ? "🤖 origem automática" : "👤 origem humana"}</span></div>
          ${p.base_outdated ? `<div class="gov-warn">⚠️ A versão base (${esc(p.base_version)}) ficou desatualizada: a oficial agora é ${esc(p.ontology_version)}.
             ${reopen ? "Use “Reabrir sobre a versão atual”." : `O ${esc(OntoGov.meta.roles[builderRole()])} responsável precisa reabrir a proposta sobre a versão atual.`}</div>` : ""}
          <div class="gov-actions">
            ${btn("iniciar_analise", "▶ Iniciar análise", "btn-primary")}
            ${canOpen ? `<button class="btn btn-sm ${editable ? "btn-primary" : ""}" data-act="open">${editable ? "✏️ Abrir cópia de trabalho no editor" : "🔍 Revisar no editor (diff)"}</button>` : ""}
            ${btn("submeter", "🛡️ Submeter à verificação", "btn-emerald")}
            ${btn("aprovar", "✅ Aprovar", "btn-emerald")}
            ${btn("solicitar_ajustes", "↩ Solicitar ajustes", "btn-amber")}
            ${btn("rejeitar", "⛔ Rejeitar", "btn-rose")}
            ${btn("reprocessar_preparacao", "🔄 Pedir nova preparação ao agente", "btn-amber")}
            ${btn("publicar", "🚀 Publicar nova versão", "btn-emerald")}
            ${reopen ? `<button class="btn btn-sm btn-amber" data-act="reabrir_base_atual">♻ Reabrir sobre a versão atual</button>` : ""}
          </div>
          ${blockedReasons(a, p.status)}
          ${packageHtml(p, a)}
          <div class="gov-two">
            <div class="gov-card">
              <dl class="gov-dl">
                <dt>Ontologia</dt><dd>${esc(p.ontology_name)} (oficial v${esc(p.ontology_version)})</dd>
                <dt>Versão base</dt><dd>${esc(p.base_version || "— (definida ao iniciar a análise)")}</dd>
                <dt>Solicitante</dt><dd>${esc(p.requester_name)} · ${fmtDate(p.created_at)}</dd>
                <dt>Ajustes por</dt><dd>${esc(p.assignee_name || "—")}</dd>
                <dt>Branch Git</dt><dd class="mono">${esc(p.branch || "—")} ${p.working_commit ? `@ ${esc(p.working_commit.slice(0, 8))}` : ""}</dd>
                <dt>Elementos afetados</dt><dd>${(p.affected_elements || []).map((x) => `<code>${esc(x)}</code>`).join(" ") || "—"}</dd>
                <dt>Fonte</dt><dd>${esc(p.source || "—")}</dd>
                ${p.decided_by_name ? `<dt>Decisão</dt><dd>${esc(p.decided_by_name)} · ${fmtDate(p.decided_at)}${p.decision_reason ? ` — ${esc(p.decision_reason)}` : ""}</dd>` : ""}
                ${p.published_version ? `<dt>Publicada em</dt><dd>v${esc(p.published_version)}</dd>` : ""}
              </dl>
            </div>
            <div class="gov-card">
              <div class="gov-label">Descrição</div><p class="pre">${esc(p.description)}</p>
              <div class="gov-label">Justificativa</div><p class="pre">${esc(p.justification)}</p>
              ${p.evidence ? `<div class="gov-label">Evidência</div><p class="pre small">${esc(p.evidence)}</p>` : ""}
            </div>
          </div>
          ${candidatesHtml(p.candidates)}
          <h4 class="gov-h">Verificação automática</h4>
          ${reportHtml(p)}
          ${diffHtml(p.diff_summary)}
          <div class="gov-two">
            <div class="gov-card">
              <div class="gov-card-head"><strong>💬 Deliberação (${p.comments.length})</strong></div>
              ${p.comments.map((c) => `<div class="comment"><div class="gov-muted">${esc(c.author)} · ${esc((OntoGov.meta.roles || {})[c.author_role] || c.author_role)} · ${fmtDate(c.created_at)}</div><div class="pre">${esc(c.body)}</div></div>`).join("") || `<div class="gov-muted">Sem comentários.</div>`}
              ${a.comentar && a.comentar.allowed ? `<textarea class="textarea" id="commentText" rows="2" placeholder="Comentar…"></textarea>
                <div class="form-row"><button class="btn btn-sm" id="btnComment">Comentar</button></div>` : ""}
            </div>
            <div class="gov-card">
              <div class="gov-card-head"><strong>🧾 Histórico e auditoria</strong></div>
              <ol class="timeline">${p.events.map((e) => `<li><span class="gov-muted">${fmtDate(e.created_at)}</span>
                <strong>${esc(e.actor)}</strong> — ${esc(e.action)}${e.to_status && e.to_status !== e.from_status ? ` → ${statusChip(e.to_status)}` : ""}
                ${e.note ? `<div class="small pre">${esc(e.note)}</div>` : ""}</li>`).join("")}</ol>
            </div>
          </div>`;

        $("govBack").onclick = () => { state.view = null; renderGov(); };
        if ($("btnComment")) {
            $("btnComment").onclick = async () => {
                try {
                    await api("POST", `/api/proposals/${p.id}/comments`, { body: $("commentText").value });
                    renderGov();
                } catch (e) { showToast(e.message); }
            };
        }
        body.querySelectorAll("[data-act]").forEach((b) => (b.onclick = () => runAction(p, b.dataset.act, b)));

        // Enquanto o agente prepara a publicação (evento na fila), atualiza o detalhe sozinho
        if ((p.publication_package || {}).status === "preparando") {
            setTimeout(() => {
                const stillHere = $("govModal").classList.contains("open") && state.view && state.view.proposalId === p.id;
                if (stillHere) renderGov();
            }, 2500);
        }
    }

    // Pacote de publicação preparado pelo agente LLM (consumidor do evento proposta.aprovada)
    function packageHtml(p, a) {
        const pkg = p.publication_package;
        if (!pkg || !["aprovada", "publicada"].includes(p.status)) return "";
        const head = `<div class="gov-card-head"><strong>📦 Pacote de publicação — agente LLM</strong>
            <span class="gov-muted">evento proposta.aprovada → mensageria → agente-publicacao</span></div>`;
        if (pkg.status === "preparando") {
            return `<div class="gov-card pkg pkg-wait">${head}
              <div>⏳ O agente está preparando a publicação (reverificação, versão e notas). Esta tela atualiza sozinha.</div></div>`;
        }
        if (pkg.status === "erro" || pkg.status === "bloqueada") {
            return `<div class="gov-card pkg pkg-bad">${head}
              <div>${pkg.status === "bloqueada" ? "⛔ Preparação bloqueada" : "❌ Falha na preparação"}: ${esc(pkg.message || "")}</div></div>`;
        }
        const published = p.status === "publicada";
        const canPublish = a.publicar && a.publicar.allowed;
        const notesMd = published ? (pkg.published_release_notes_md || pkg.release_notes_md) : pkg.release_notes_md;
        const rs = pkg.reasoner || {};
        return `<div class="gov-card pkg pkg-ok">${head}
          <dl class="gov-dl">
            <dt>Nova versão</dt><dd><strong>${esc(pkg.proposed_version)}</strong> (atual ${esc(pkg.current_version)}) ·
              <span class="impact impact-${esc(pkg.impact)}">${esc(pkg.impact)}</span></dd>
            <dt>Reverificação</dt><dd>${esc(rs.status)} — ${esc(rs.message || "")} ${rs.duration_s ? `(${rs.duration_s}s)` : ""}</dd>
            <dt>Notas</dt><dd>${pkg.model ? `geradas por <code>${esc(pkg.model)}</code>` : esc(pkg.llm_note || "geradas sem LLM")}
              ${published && pkg.notes_edited_by_human ? " · editadas por humano antes de publicar" : ""}</dd>
            <dt>Preparado em</dt><dd>${fmtDate(pkg.prepared_at)}</dd>
          </dl>
          ${canPublish
              ? `<label class="gov-label" for="pkgNotes">Notas de versão (revise ou edite antes de publicar)</label>
                 <textarea class="textarea mono" id="pkgNotes" rows="10">${esc(notesMd || "")}</textarea>`
              : renderMarkdown(notesMd || "_Sem notas._")}
        </div>`;
    }

    function blockedReasons(actions, status) {
        // Explica por que a ação principal da etapa atual não está disponível para este usuário
        const stageAction = { em_validacao: "aprovar", aprovada: "publicar", em_analise: "submeter",
            inconsistente: "submeter", aguardando_ajustes: "submeter" }[status];
        const keys = stageAction ? [stageAction] : [];
        const msgs = keys
            .filter((k) => actions[k] && !actions[k].allowed && actions[k].reason && !/papel/.test(actions[k].reason))
            .map((k) => `<li><strong>${esc(actions[k].label)}:</strong> ${esc(actions[k].reason)}</li>`);
        return msgs.length ? `<ul class="gov-blocked">${msgs.join("")}</ul>` : "";
    }

    async function runAction(p, action, button) {
        try {
            if (action === "open") return await openProposalInEditor(p);
            let payload;
            if (action === "rejeitar" || action === "solicitar_ajustes") {
                const reason = await govPrompt({
                    title: action === "rejeitar" ? `Rejeitar a proposta #${p.id}` : `Solicitar ajustes na proposta #${p.id}`,
                    text: action === "rejeitar" ? "Justificativa (fica registrada no histórico):" : "O que precisa ser ajustado:",
                    required: true
                });
                if (reason === null) return;
                payload = { reason };
            }
            if (action === "aprovar") {
                const ok = await govPrompt({ title: `Aprovar a proposta #${p.id}`, text: "Comentário opcional da aprovação:", okLabel: "Aprovar" });
                if (ok === null) return;
                payload = { reason: ok };
            }
            if (action === "publicar") {
                const ok = await govPrompt({
                    title: `Publicar a proposta #${p.id}`, input: false, okLabel: "Publicar",
                    text: `Será publicada a versão ${(p.publication_package || {}).proposed_version || "?"} de ${p.ontology_name} (impacto ${p.impact || "?"}), com as notas revisadas, tag Git, documentação e registro no Version Log.`
                });
                if (!ok) return;
                payload = { release_notes: $("pkgNotes") ? $("pkgNotes").value : "" };
            }
            button.disabled = true;
            if (action === "submeter") showToast("Executando raciocinador e checagem FAIR…");
            if (action === "aprovar") showToast("Aprovada: evento enviado à mensageria; o agente LLM vai preparar a publicação.");
            const res = await api("POST", `/api/proposals/${p.id}/actions/${action}`, payload || {});
            if (action === "publicar") showToast(`Publicada a versão ${res.version} (${res.impact}) — tag ${res.tag}.`);
            else showToast(`Proposta #${p.id}: ${(OntoGov.meta.statuses[(res.status || (res.proposal || {}).status)] || "atualizada")}.`);
            if (OntoGov.context && OntoGov.context.proposalId === p.id) {
                OntoGov.context.status = res.status || (res.proposal || {}).status;
                renderContextBar();
            }
            renderGov();
        } catch (e) {
            showToast(e.message);
            if (button) button.disabled = false;
        }
    }

    // ---------- Aba: Validação ----------
    async function renderValidationTab(body) {
        if (state.view && state.view.proposalId) return renderProposalDetail(body, state.view.proposalId);
        const isValidator = OntoGov.auth.user.role === validatorRole();
        return renderProposalList(body, {
            status: "em_validacao",
            intro: `<p class="gov-hint">${isValidator
                ? "Propostas consistentes aguardando sua validação. Abra uma proposta para ver o relatório do raciocinador, o diff e decidir (aprovar, rejeitar ou solicitar ajustes). Ao aprovar, o evento vai para a mensageria e o agente LLM prepara a publicação."
                : `Propostas consistentes aguardando o ${esc(OntoGov.meta.roles[validatorRole()])}. Stakeholders podem contribuir comentando.`}</p>`
        });
    }

    // ---------- Aba: Version Log / CDL ----------
    async function renderHistoryTab(body) {
        const oid = state.cdlOntology || (state.ontologies[0] && state.ontologies[0].id);
        if (!oid) {
            body.innerHTML = `<div class="gov-empty"><p>Nenhuma ontologia cadastrada.</p></div>`;
            return;
        }
        state.cdlOntology = oid;
        const examples = ["VERSIONS", "CHANGES", "CHANGES WHERE impact=major", "CHANGES WHERE kind=inferred",
            "HISTORY Pessoa", "WHO CHANGED Pessoa", "STATE Pessoa AT 1.0.0", "CHANGES FROM 1.0.0 TO 2.0.0"];
        body.innerHTML = `
          <div class="gov-toolbar">
            <select class="select" id="cdlOnto">${ontologyOptions(oid, false)}</select>
            <input class="input mono grow" id="cdlQuery" value="${esc(state.cdlQuery || "CHANGES")}" />
            <button class="btn btn-sm btn-primary" id="cdlRun">Executar CDL</button>
          </div>
          <div class="chip-list">${examples.map((q) => `<span class="chip" data-q="${esc(q)}">${esc(q)}</span>`).join("")}</div>
          <p class="gov-hint">CDL (Change Definition Language): consultas temporais sobre o Version Log — alterações declaradas e
            inferências materializadas, por conceito e por versão. Veja WIN-04 em Procedimentos.</p>
          <div id="cdlResult"></div>`;
        const run = async () => {
            state.cdlQuery = $("cdlQuery").value;
            state.cdlOntology = +$("cdlOnto").value;
            const out = $("cdlResult");
            try {
                const res = await api("POST", `/api/ontologies/${state.cdlOntology}/cdl`, { query: state.cdlQuery });
                out.innerHTML = (res.description ? `<p class="gov-hint">${esc(res.description)}</p>` : "") + cdlTable(res);
            } catch (e) {
                out.innerHTML = `<div class="gov-error">${esc(e.message)}</div>`;
            }
        };
        $("cdlRun").onclick = run;
        $("cdlQuery").onkeydown = (e) => { if (e.key === "Enter") run(); };
        $("cdlOnto").onchange = run;
        body.querySelectorAll("[data-q]").forEach((c) => (c.onclick = () => { $("cdlQuery").value = c.dataset.q; run(); }));
        run();
    }

    function cdlTable(res) {
        if (!res.rows.length) return `<div class="gov-muted">Nenhum resultado.</div>`;
        const cell = (col, v) => {
            if (Array.isArray(v)) {
                return v.length ? `<details><summary>${v.length} tripla(s)</summary>${triplesTable(v)}</details>` : "—";
            }
            if (col === "concept_iri" || col === "subject" || col === "object" || col === "predicate") {
                return `<span title="${esc(v)}" class="mono">${shortIri(String(v).replace(/^<|>$/g, ""))}</span>`;
            }
            if (col === "impact" && v) return `<span class="impact impact-${esc(v)}">${esc(v)}</span>`;
            if (/_at$/.test(col)) return fmtDate(v);
            return v == null || v === "" ? "—" : esc(v);
        };
        return `<div class="gov-muted">${res.rows.length} linha(s)</div>
          <div class="table-scroll"><table class="gov-table"><thead><tr>${res.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
          <tbody>${res.rows.map((r) => `<tr>${res.columns.map((c) => `<td>${cell(c, r[c])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
    }

    // ---------- Aba: Agente LLM ----------
    async function renderAgentTab(body) {
        const enabled = OntoGov.meta.agent_enabled;
        const allowed = can("executar_agente");
        const llm = OntoGov.meta.agent_llm || {};
        const llmName = llm.model ? `${llm.label} · ${llm.model}` : (llm.label || "LLM");
        body.innerHTML = `
          <p class="gov-hint">Pipeline de Ontology Learning: o agente (<strong>${esc(llmName)}</strong>) lê o texto do domínio, propõe classes, relações e
            atributos com definição e evidência, descarta duplicatas por <strong>similaridade vetorial</strong>, anexa as anotações
            FAIR e <strong>abre automaticamente uma solicitação</strong>. Ele nunca altera a versão oficial (SOP-02).</p>
          ${!enabled ? `<div class="gov-warn">Agente desativado: defina <code>LLM_API_KEY</code> no arquivo <code>.env</code> (provedor ${esc(llm.label || "Gemini")}) e reinicie os containers.</div>` : ""}
          ${!allowed ? `<div class="gov-warn">Só o Engenheiro de Conhecimento dispara a ingestão do agente.</div>` : ""}
          <div class="gov-card">
            <div class="gov-grid">
              <label>Ontologia<select class="select" id="agOnto">${ontologyOptions(state.cdlOntology, false)}</select></label>
              <label>Fonte (dcterms:source)<input class="input" id="agSource" placeholder="Ex.: Regimento interno, 2026" /></label>
              <label class="span2">Texto do domínio
                <textarea class="textarea" id="agText" rows="8" placeholder="Cole aqui o trecho do documento…"></textarea></label>
              <label>Ou carregar arquivo de texto<input type="file" class="input" id="agFile" accept=".txt,.md,.csv" /></label>
              <label>Máximo de candidatos<input type="number" class="input" id="agMax" value="15" min="1" max="60" /></label>
            </div>
            <div class="form-row"><button class="btn btn-emerald btn-sm" id="agRun" ${enabled && allowed && state.ontologies.length ? "" : "disabled"}>🤖 Executar agente</button></div>
          </div>
          <div id="agResult"></div>`;
        $("agFile").onchange = async (e) => {
            const f = e.target.files[0];
            if (!f) return;
            $("agText").value = await f.text();
            if (!$("agSource").value) $("agSource").value = f.name;
        };
        $("agRun").onclick = async () => {
            const btn = $("agRun");
            btn.disabled = true;
            btn.textContent = "Enviando para a fila…";
            const out = $("agResult");
            try {
                // Assíncrono: o pedido vira o evento agente.ingestao_solicitada na mensageria;
                // o agente de Ontology Learning o consome e abre a proposta.
                let job = await api("POST", "/api/agent/run", {
                    ontology_id: +$("agOnto").value, source: $("agSource").value, text: $("agText").value,
                    max_candidates: +$("agMax").value || 15
                });
                const labels = { na_fila: "📨 Na fila da mensageria", processando: `🤖 Agente processando (${llmName})…` };
                while (job.status === "na_fila" || job.status === "processando") {
                    out.innerHTML = `<div class="report">${labels[job.status]} — trabalho #${job.id}</div>`;
                    btn.textContent = labels[job.status];
                    await new Promise((r) => setTimeout(r, 2000));
                    if (!$("agResult")) return; // usuário trocou de aba
                    job = await api("GET", `/api/agent/jobs/${job.id}`);
                }
                if (job.status === "erro") throw new Error(job.error || "Falha no agente.");
                const res = job.result || {};
                out.innerHTML = `
                  ${res.proposal_id ? `<div class="report report-ok">Solicitação <a href="#" data-prop="${res.proposal_id}">#${res.proposal_id}</a> aberta automaticamente
                    pelo agente com ${res.candidates.length} candidato(s). Modelo: ${esc(res.model)}.</div>`
                    : `<div class="gov-warn">Nenhum candidato novo depois da filtragem.</div>`}
                  ${candidatesHtml(res.candidates)}
                  ${(res.filtered_out || []).length ? `<details class="gov-details"><summary>Descartados pela filtragem vetorial (${res.filtered_out.length})</summary>
                    <ul>${res.filtered_out.map((c) => `<li><code>${esc(c.name)}</code> — ${esc(c.reason)} (similaridade ${esc(c.similarity)})</li>`).join("")}</ul></details>` : ""}`;
                out.querySelectorAll("[data-prop]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); openGov("solicitacoes", { proposalId: +a.dataset.prop }); }));
            } catch (e) {
                out.innerHTML = `<div class="gov-error">${esc(e.message)}</div>`;
            } finally {
                if ($("agRun")) {
                    btn.disabled = false;
                    btn.textContent = "🤖 Executar agente";
                }
            }
        };
    }

    // ---------- Aba: Procedimentos (SOP/WIN) ----------
    async function renderSopTab(body) {
        const docs = await api("GET", "/api/governance/sops");
        const current = state.sop || (docs[0] && docs[0].id);
        body.innerHTML = `
          <div class="gov-split">
            <ul class="gov-nav">${docs.map((d) => `<li class="${d.id === current ? "active" : ""}" data-sop="${esc(d.id)}">${esc(d.title)}</li>`).join("")}</ul>
            <div id="sopContent" class="gov-doc"></div>
          </div>`;
        body.querySelectorAll("[data-sop]").forEach((li) => (li.onclick = () => { state.sop = li.dataset.sop; renderGov(); }));
        if (current) {
            const doc = await api("GET", `/api/governance/sops/${encodeURIComponent(current)}`);
            $("sopContent").innerHTML = renderMarkdown(doc.content);
        }
    }

    // ---------- Aba: Eventos e agentes (mensageria) ----------
    const JOB_KIND = { ontology_learning: "Ontology Learning", preparar_publicacao: "Preparar publicação" };
    const JOB_STATUS = { na_fila: "📨 na fila", processando: "🤖 processando", concluido: "✅ concluído", erro: "❌ erro" };

    async function renderEventsTab(body) {
        const data = await api("GET", "/api/governance/events?limit=120");
        const bus = data.bus;
        body.innerHTML = `
          <p class="gov-hint">Cada ação da governança grava um <strong>evento de domínio</strong> no Postgres (outbox, na mesma transação)
            e o publica no <strong>Redis Stream</strong> <code>${esc(bus.stream)}</code>. Os <strong>agentes LLM</strong> são consumidores
            desse stream: o <em>agente-publicacao</em> reage a <code>proposta.aprovada</code> e o <em>agente-ontology-learning</em>
            a <code>agente.ingestao_solicitada</code>.</p>
          <div class="gov-toolbar"><button class="btn btn-sm" id="evRefresh">🔄 Atualizar</button></div>
          <div class="gov-two">
            <div class="gov-card">
              <div class="gov-card-head"><strong>Mensageria</strong>
                <span class="${bus.online ? "st-chip st-ok" : "st-chip st-err"}">${bus.online ? "online" : "fora do ar"}</span></div>
              <dl class="gov-dl">
                <dt>Stream</dt><dd class="mono">${esc(bus.stream)} · ${bus.length ?? "—"} mensagem(ns)</dd>
                <dt>Outbox pendente</dt><dd>${bus.outbox_pending} evento(s) aguardando envio</dd>
                ${bus.error ? `<dt>Erro</dt><dd>${esc(bus.error)}</dd>` : ""}
              </dl>
            </div>
            <div class="gov-card">
              <div class="gov-card-head"><strong>Agentes (consumer groups)</strong></div>
              ${bus.groups.length ? `<table class="gov-table"><thead><tr><th>Agente</th><th>Consumidores</th><th>Pendentes</th><th>Atraso</th></tr></thead>
                <tbody>${bus.groups.map((g) => `<tr><td><code>${esc(g.name)}</code></td><td>${g.consumers}</td><td>${g.pending}</td><td>${g.lag ?? "—"}</td></tr>`).join("")}</tbody></table>`
                : `<div class="gov-muted">Nenhum agente inscrito (o serviço <code>agentes</code> está rodando?).</div>`}
            </div>
          </div>
          <div class="gov-card">
            <div class="gov-card-head"><strong>Trabalhos dos agentes</strong></div>
            ${data.jobs.length ? `<div class="table-scroll"><table class="gov-table"><thead><tr><th>#</th><th>Agente</th><th>Status</th><th>Ontologia</th><th>Proposta</th><th>Pedido por</th><th>Resultado</th><th>Atualizado</th></tr></thead>
              <tbody>${data.jobs.map((j) => `<tr><td>${j.id}</td><td>${esc(JOB_KIND[j.kind] || j.kind)}</td><td>${JOB_STATUS[j.status] || esc(j.status)}</td>
                <td>${esc(j.ontology_name || "—")}</td><td>${j.proposal_id ? `<a href="#" data-prop="${j.proposal_id}">#${j.proposal_id}</a>` : "—"}</td>
                <td>${esc(j.requested_by_name || "—")}</td><td class="small">${esc(j.error || j.summary || "")}</td><td>${fmtDate(j.updated_at)}</td></tr>`).join("")}</tbody></table></div>`
              : `<div class="gov-muted">Nenhum trabalho ainda.</div>`}
          </div>
          <div class="gov-card">
            <div class="gov-card-head"><strong>Eventos recentes</strong><span class="gov-muted">${data.events.length} mais recentes</span></div>
            <div class="table-scroll"><table class="gov-table"><thead><tr><th>#</th><th>Evento</th><th>Agregado</th><th>Ator</th><th>Detalhe</th><th>Criado</th><th>No stream</th></tr></thead>
              <tbody>${data.events.map((e) => `<tr><td>${e.id}</td><td><code>${esc(e.type)}</code></td><td class="mono small">${esc(e.aggregate)}</td>
                <td>${esc(e.actor || "—")}</td>
                <td class="small">${esc([e.payload.to_status && `→ ${e.payload.to_status}`, e.payload.note, e.payload.version && `v${e.payload.version}`].filter(Boolean).join(" · "))}</td>
                <td>${fmtDate(e.created_at)}</td><td>${e.published_at ? "✅" : "⏳ outbox"}</td></tr>`).join("")}</tbody></table></div>
          </div>`;
        $("evRefresh").onclick = () => renderGov();
        body.querySelectorAll("[data-prop]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); openGov("solicitacoes", { proposalId: +a.dataset.prop }); }));
    }

    // ---------- Aba: Papéis e acesso ----------
    function renderRolesTab(body) {
        const meta = OntoGov.meta;
        const roles = ["engenheiro", "especialista", "stakeholder", "agente"];
        const labels = {
            consultar_ontologia: "Consultar ontologia", consultar_historico: "Consultar histórico (Version Log)",
            solicitar_alteracao: "Solicitar alterações", comentar: "Comentar / deliberar propostas",
            gerar_candidatos: "Gerar candidatos automaticamente", executar_agente: "Disparar ingestão do Agente LLM",
            cadastrar_ontologia: "Cadastrar ontologias", analisar_proposta: "Assumir/analisar solicitação",
            editar_ontologia: "Criar/alterar classes, relações e triplas", corrigir_triplas: "Corrigir novas triplas",
            submeter_verificacao: "Submeter à verificação automática", validar_alteracao: "Validar / aprovar / rejeitar",
            publicar_versao: "Publicar nova versão (pacote preparado pelo agente)",
            exportar_ontologia: "Exportar a ontologia (.owl)", registrar_versao_editor: "Alterar a ontologia no editor 3D"
        };
        const user = OntoGov.auth.user;
        body.innerHTML = `
          <p class="gov-hint">Matriz de permissões do modelo de governança (seção 2), aplicada no servidor em cada requisição.
            ${user ? `Seu papel: <strong>${esc(user.role_label)}</strong>.` : ""}</p>
          <div class="table-scroll"><table class="gov-table matrix">
            <thead><tr><th>Funcionalidade</th>${roles.map((r) => `<th>${esc(meta.roles[r])}</th>`).join("")}</tr></thead>
            <tbody>${Object.entries(meta.permissions).map(([perm, rs]) => `<tr><td>${esc(labels[perm] || perm)}</td>
              ${roles.map((r) => `<td class="${rs.includes(r) ? "yes" : "no"}">${rs.includes(r) ? "Sim" : "Não"}</td>`).join("")}</tr>`).join("")}</tbody>
          </table></div>
          <ul class="gov-hint">
            <li>O <strong>${esc(meta.roles[builderRole()])}</strong> faz os ajustes na ontologia; o <strong>${esc(meta.roles[validatorRole()])}</strong> aprova e publica.</li>
            <li>A aprovação gera o evento <code>proposta.aprovada</code> na mensageria; o agente LLM prepara o pacote (versão, reverificação, notas) e um humano publica.</li>
            <li>Quem fez os ajustes nas triplas não aprova a própria alteração (quem só abriu a solicitação pode aprovar).</li>
            <li>Nenhuma alteração gerada automaticamente é publicada sem validação humana.</li>
            <li>A publicação só é permitida para propostas com status <strong>Aprovada</strong>.</li>
            <li>Licença padrão das ontologias: <strong>CC BY 4.0</strong> (ou CC0), declarada em <code>dcterms:license</code>.</li>
          </ul>`;
    }

    // ------------------------------------------------------------------
    // Inicialização
    // ------------------------------------------------------------------
    function bind() {
        $("btnOpenGov").onclick = () => openGov(state.tab);
        $("btnSendEvo").onclick = sendEvolutionToSpecialist;
        $("btnCloseGov").onclick = closeGov;
        $("btnGovLogout").onclick = logout;
        $("btnGovNotif").onclick = (e) => toggleNotifPanel(e.currentTarget);
        document.addEventListener("click", (e) => {
            if (!e.target.closest("#notifPanel") && !e.target.closest(".notif-bell")) closeNotifPanel();
        });
        window.addEventListener("resize", positionNotifPanel);
        document.querySelectorAll("[data-gov-tab]").forEach((b) => (b.onclick = () => openGov(b.dataset.govTab)));
        document.addEventListener("keydown", (e) => {
            if (e.key !== "Escape") return;
            if (!$("notifPanel").hidden) closeNotifPanel();
            else if ($("govPromptModal").classList.contains("open")) $("govPromptCancel").click();
            else if ($("govModal").classList.contains("open")) closeGov();
        });
    }

    window.addEventListener("DOMContentLoaded", () => {
        bind();
        renderAuthArea();
        refreshAuth();
        // Notificações: carga inicial, a cada 10 s com a aba visível e ao voltar para a aba
        ensureMeta().catch(() => {}).finally(() => loadNotifications());
        setInterval(() => { if (!document.hidden) loadNotifications(); }, NOTIF_POLL_MS);
        document.addEventListener("visibilitychange", () => { if (!document.hidden) loadNotifications(); });
    });
})();
