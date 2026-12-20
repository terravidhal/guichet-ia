(() => {
  "use strict";

  const AGENT_LABELS = {
    agent_faq: "Agent information",
    agent_reclamations: "Agent réclamations",
    agent_paiements: "Agent paiements et gains",
    agent_compte: "Agent comptes et identité",
    agent_jeu_responsable: "Agent jeu responsable",
  };
  const CATEGORY_LABELS = {
    information: "Information documentaire",
    reclamation: "Réclamation",
    paiement_gains: "Paiements et gains",
    compte_identite: "Compte et identité",
    jeu_responsable: "Jeu responsable",
    hors_sujet: "Hors sujet",
  };
  const STATUS_LABELS = {
    completed: "Terminée",
    waiting_approval: "Attend un superviseur",
    clarification: "Clarification demandée",
    refused: "Refusée",
    rejected: "Refusée par le superviseur",
    escalated: "Escaladée",
  };
  const STATUS_TONES = {
    completed: "success",
    waiting_approval: "warning",
    clarification: "info",
    refused: "danger",
    rejected: "danger",
    escalated: "danger",
  };
  const TOOL_LABELS = {
    search_client: "Recherche client",
    get_ticket: "Lecture du ticket",
    create_ticket: "Création du ticket",
    get_payment_status: "Statut des paiements",
    update_ticket: "Mise à jour du ticket",
    propose_refund: "Proposition de remboursement",
    propose_goodwill_credit: "Proposition de geste commercial",
    propose_account_unblock: "Proposition de déblocage de compte",
    activate_auto_exclusion: "Activation de l'auto-exclusion",
  };
  const ACTION_STATUS_LABELS = {
    ok: "exécutée",
    pending_approval: "en attente de validation",
    denied: "refusée",
    error: "erreur",
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function slugify(value) {
    return String(value)
      .replace(/[*_`]/g, "")
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "") || "section";
  }

  function sourceHref(source) {
    return `/ui/documents/${encodeURIComponent(source.document_id)}#${slugify(source.section)}`;
  }

  function cleanExcerpt(value, section) {
    let text = String(value || "").replace(/\r\n?/g, " ");
    text = text.replace(/^\s*#{1,6}\s+/, "");
    const sectionLabel = String(section || "").trim();
    if (sectionLabel && text.trimStart().startsWith(sectionLabel)) {
      text = text.trimStart().slice(sectionLabel.length);
    }
    text = text.replace(/^\s*[-•*]\s+/, "");
    text = text.replace(/(^|\s)#{1,6}\s+/g, "$1");
    text = text.replace(/\*\*/g, "").replace(/`/g, "");
    text = text.replace(/(\s*\|\s*:?-{2,}:?\s*)+\|?/g, " ");
    text = text.replace(/\s*\|\s*/g, " · ");
    text = text.replace(/\s*·\s*(?=·)/g, " ");
    text = text.replace(/\s*:\s*·\s*/g, " : ");
    text = text.replace(/\s+/g, " ").replace(/^\s*·\s*|\s*·\s*$/g, "").trim();
    return text.length > 200 ? `${text.slice(0, 197).trimEnd()}…` : text;
  }

  function appendInline(container, text, byCitation, citationIndex) {
    const value = String(text || "");
    const pattern = /\*\*([^*]+)\*\*|\[([^\[\]§]+?)\s+§\s+([^\[\]]+?)\]/g;
    let cursor = 0;
    let match;
    while ((match = pattern.exec(value)) !== null) {
      if (match.index > cursor) {
        container.appendChild(document.createTextNode(value.slice(cursor, match.index)));
      }
      if (match[1] !== undefined) {
        container.appendChild(el("strong", "", match[1]));
      } else {
        const citation = `[${match[2].trim()} § ${match[3].trim()}]`;
        const source = byCitation.get(citation);
        if (source) {
          const number = citationIndex.get(citation);
          const link = el("a", "citation-link", number ? `[${number}]` : citation);
          link.href = sourceHref(source);
          link.title = citation;
          container.appendChild(link);
        } else {
          container.appendChild(document.createTextNode(match[0]));
        }
      }
      cursor = match.index + match[0].length;
    }
    if (cursor < value.length) {
      container.appendChild(document.createTextNode(value.slice(cursor)));
    }
  }

  function appendTable(container, rows, byCitation, citationIndex) {
    if (!rows.length) return;
    const wrapper = el("div", "table-scroll answer-table-wrap");
    const table = el("table", "data-table answer-table");
    const header = rows[0];
    const hasHeader = rows.length > 1;
    if (hasHeader) {
      const thead = el("thead");
      const headRow = el("tr");
      for (const cell of header) {
        const th = el("th");
        th.scope = "col";
        appendInline(th, cell, byCitation, citationIndex);
        headRow.appendChild(th);
      }
      thead.appendChild(headRow);
      table.appendChild(thead);
    }
    const tbody = el("tbody");
    for (const row of hasHeader ? rows.slice(1) : rows) {
      const tr = el("tr");
      for (const cell of row) {
        const td = el("td");
        appendInline(td, cell, byCitation, citationIndex);
        tr.appendChild(td);
      }
      tbody.appendChild(tr);
    }
    table.appendChild(tbody);
    wrapper.appendChild(table);
    container.appendChild(wrapper);
  }

  function appendAnswerWithCitations(container, answer, byCitation, citationIndex) {
    const lines = String(answer || "").replace(/\r\n?/g, "\n").split("\n");
    let index = 0;
    while (index < lines.length) {
      const trimmed = lines[index].trim();
      if (!trimmed) {
        index += 1;
        continue;
      }
      if (trimmed.startsWith("|") && trimmed.endsWith("|")) {
        const rows = [];
        while (index < lines.length) {
          const rowLine = lines[index].trim();
          if (!(rowLine.startsWith("|") && rowLine.endsWith("|"))) break;
          const isSeparator = /^\|[\s:|-]+\|$/.test(rowLine) && rowLine.includes("-");
          if (!isSeparator) {
            rows.push(rowLine.slice(1, -1).split("|").map((cell) => cell.trim()));
          }
          index += 1;
        }
        appendTable(container, rows, byCitation, citationIndex);
        continue;
      }
      const bulletMatch = trimmed.match(/^(?:[•*+-]|\d+[.)])\s+(.+)$/);
      if (bulletMatch) {
        const ordered = /^\d+[.)]\s+/.test(trimmed);
        const list = el(ordered ? "ol" : "ul", "answer-list");
        while (index < lines.length) {
          const itemLine = lines[index].trim();
          const itemMatch = itemLine.match(/^(?:[•*+-]|\d+[.)])\s+(.+)$/);
          if (!itemMatch) break;
          const li = el("li");
          appendInline(li, itemMatch[1], byCitation, citationIndex);
          list.appendChild(li);
          index += 1;
        }
        container.appendChild(list);
        continue;
      }
      const paragraphLines = [];
      while (index < lines.length) {
        const line = lines[index].trim();
        if (!line) break;
        if (line.startsWith("|") && line.endsWith("|")) break;
        if (/^(?:[•*+-]|\d+[.)])\s+/.test(line)) break;
        paragraphLines.push(line.replace(/^#{1,6}\s+/, ""));
        index += 1;
      }
      if (paragraphLines.length) {
        const paragraph = el("p", "answer-paragraph");
        appendInline(paragraph, paragraphLines.join(" "), byCitation, citationIndex);
        container.appendChild(paragraph);
      }
    }
  }

  function buildAssistantMessage(data) {
    const card = el("article", "message message-assistant");
    card.tabIndex = -1;

    const header = el("div", "message-head");
    const badges = el("div", "badge-row");
    badges.appendChild(el("span", "message-role", "Guichet"));
    if (data.agent) {
      const agentBadge = el("span", "agent-badge", AGENT_LABELS[data.agent] || data.agent);
      agentBadge.dataset.agent = data.agent;
      badges.appendChild(agentBadge);
    }
    const tone = STATUS_TONES[data.status] || "neutral";
    badges.appendChild(el("span", `badge badge-${tone}`, STATUS_LABELS[data.status] || data.status));
    if (data.category) {
      badges.appendChild(el("span", "badge badge-neutral", CATEGORY_LABELS[data.category] || data.category));
    }
    if (data.priority === "P1") {
      badges.appendChild(el("span", "badge badge-danger", "Priorité P1"));
    }
    header.appendChild(badges);

    const traceLink = el("a", "trace-link", "Voir la trace");
    traceLink.href = `/ui/trace/${encodeURIComponent(data.run_id)}`;
    header.appendChild(traceLink);
    card.appendChild(header);

    const cited = new Set((data.citations || []).map((citation) => String(citation)));
    const filteredSources = (data.sources || []).filter(
      (source) => !cited.size || cited.has(source.citation)
    );
    const sources = filteredSources.length ? filteredSources : (data.sources || []);
    const byCitation = new Map();
    const citationIndex = new Map();
    sources.forEach((source, position) => {
      if (!byCitation.has(source.citation)) byCitation.set(source.citation, source);
      if (!citationIndex.has(source.citation)) citationIndex.set(source.citation, position + 1);
    });
    const answer = el("div", "message-text message-content");
    appendAnswerWithCitations(answer, data.answer || "", byCitation, citationIndex);
    card.appendChild(answer);

    const metaParts = [];
    if (typeof data.confidence === "number") {
      metaParts.push(`Confiance du routage : ${Math.round(data.confidence * 100)} %`);
    }
    if (data.citations && data.citations.length) {
      metaParts.push(`${data.citations.length} citation${data.citations.length > 1 ? "s" : ""} vérifiée${data.citations.length > 1 ? "s" : ""}`);
    }
    if (metaParts.length) {
      card.appendChild(el("p", "meta-line", metaParts.join(" · ")));
    }

    if (sources.length) {
      const sourcesSection = el("section", "sources-section");
      sourcesSection.appendChild(el("h3", "sources-title", "Sources citées"));
      const list = el("ol", "source-list");
      for (const source of sources) {
        const item = el("li", "source-item");
        const link = el("a", "source-link");
        link.href = sourceHref(source);
        link.title = source.citation;
        link.appendChild(el("strong", "source-doc", source.document_title));
        link.appendChild(el("span", "source-section", source.section));
        item.appendChild(link);
        item.appendChild(el("p", "source-excerpt", cleanExcerpt(source.excerpt, source.section)));
        list.appendChild(item);
      }
      sourcesSection.appendChild(list);
      card.appendChild(sourcesSection);
    }

    if (data.actions && data.actions.length) {
      const actionsSection = el("section", "actions-section");
      actionsSection.appendChild(el("h3", "sources-title", "Outils mobilisés"));
      const list = el("ul", "tool-list");
      for (const action of data.actions) {
        const label = TOOL_LABELS[action.tool] || action.tool;
        const status = ACTION_STATUS_LABELS[action.status] || action.status;
        list.appendChild(el("li", "", `${label} — ${status}`));
      }
      actionsSection.appendChild(list);
      card.appendChild(actionsSection);
    }

    if (data.status === "waiting_approval" || data.approval) {
      const callout = el("div", "callout callout-warning");
      callout.appendChild(el("strong", "", "Validation humaine requise"));
      callout.appendChild(document.createTextNode(
        " La proposition d'action sensible est en attente de validation par un superviseur. Aucune action n'est exécutée avant sa décision."
      ));
      const canSupervise = document.body.dataset.canSupervise === "true";
      if (canSupervise) {
        callout.appendChild(document.createTextNode(" "));
        const approvalsLink = el("a", "", "Ouvrir la file des approbations");
        approvalsLink.href = "/ui/approvals";
        callout.appendChild(approvalsLink);
      }
      card.appendChild(callout);
    }

    return card;
  }

  function initTheme() {
    const root = document.documentElement;
    const buttons = document.querySelectorAll("[data-theme-toggle]");
    if (!buttons.length) return;

    function apply(theme, persist) {
      const next = theme === "dark" ? "dark" : "light";
      root.dataset.theme = next;
      root.classList.toggle("isdark", next === "dark");
      const label = next === "dark" ? "Passer au thème clair" : "Passer au thème sombre";
      for (const button of buttons) {
        button.setAttribute("aria-label", label);
        button.setAttribute("title", label);
      }
      if (persist) {
        try {
          localStorage.setItem("guichet-theme", next);
        } catch (_storageError) {
          /* Theme still applies for this page when storage is unavailable. */
        }
      }
      window.dispatchEvent(new Event("tvui-theme"));
    }

    apply(root.dataset.theme === "dark" ? "dark" : "light", false);
    for (const button of buttons) {
      button.addEventListener("click", () => {
        const next = root.dataset.theme === "dark" ? "light" : "dark";
        const reduce = Boolean(
          window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches
        );
        if (reduce || document.hidden || typeof document.startViewTransition !== "function") {
          apply(next, true);
          return;
        }
        const rect = button.getBoundingClientRect();
        const x = rect.left + rect.width / 2;
        const y = rect.top + rect.height / 2;
        root.style.setProperty("--tx", `${x}px`);
        root.style.setProperty("--ty", `${y}px`);
        root.style.setProperty(
          "--tr",
          `${Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y))}px`
        );
        root.classList.add("theme-anim");
        const transition = document.startViewTransition(() => apply(next, true));
        if (transition && transition.finished && typeof transition.finished.finally === "function") {
          transition.finished.catch(() => {}).finally(() => root.classList.remove("theme-anim"));
        } else {
          root.classList.remove("theme-anim");
        }
      });
    }
  }

  function initSidebar() {
    const drawer = document.getElementById("mobile-sidebar");
    if (!drawer) return;
    const openButtons = document.querySelectorAll("[data-menu-open]");
    const closeButtons = drawer.querySelectorAll("[data-menu-close]");
    const links = drawer.querySelectorAll("a");

    function setOpen(open) {
      drawer.classList.toggle("is-open", open);
      drawer.setAttribute("aria-hidden", open ? "false" : "true");
      document.body.classList.toggle("nav-open", open);
      for (const button of openButtons) {
        button.setAttribute("aria-expanded", open ? "true" : "false");
      }
    }

    for (const button of openButtons) {
      button.addEventListener("click", () => setOpen(true));
    }
    for (const button of closeButtons) {
      button.addEventListener("click", () => setOpen(false));
    }
    for (const link of links) {
      link.addEventListener("click", () => setOpen(false));
    }
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && drawer.classList.contains("is-open")) {
        setOpen(false);
      }
    });
  }

  function initCommandMenu() {
    const backdrop = document.getElementById("command-menu");
    const input = document.getElementById("command-input");
    if (!backdrop || !input) return;
    const openButtons = document.querySelectorAll("[data-command-open]");
    const items = Array.from(backdrop.querySelectorAll(".command-item"));
    const empty = backdrop.querySelector(".command-empty");
    let previousFocus = null;

    function filter() {
      const query = input.value.trim().toLowerCase();
      let visible = 0;
      for (const item of items) {
        const matches = !query || item.textContent.toLowerCase().includes(query);
        item.parentElement.hidden = !matches;
        if (matches) visible += 1;
      }
      if (empty) empty.hidden = visible > 0;
    }

    function open() {
      previousFocus = document.activeElement;
      backdrop.hidden = false;
      input.value = "";
      filter();
      input.focus();
    }

    function close() {
      if (backdrop.hidden) return;
      backdrop.hidden = true;
      input.value = "";
      filter();
      if (previousFocus && typeof previousFocus.focus === "function") {
        previousFocus.focus();
      }
      previousFocus = null;
    }

    for (const button of openButtons) {
      button.addEventListener("click", open);
    }
    for (const item of items) {
      item.addEventListener("click", close);
    }
    backdrop.addEventListener("click", (event) => {
      if (event.target === backdrop) close();
    });
    input.addEventListener("input", filter);
    document.addEventListener("keydown", (event) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        if (backdrop.hidden) open();
        else close();
      } else if (event.key === "Escape" && !backdrop.hidden) {
        close();
      }
    });
  }

  function initDemoAccounts() {
    const emailInput = document.getElementById("email");
    const passwordInput = document.getElementById("password");
    if (!emailInput || !passwordInput) return;
    const status = document.getElementById("login-status");
    const submit = document.querySelector("#login-form button[type=submit]");
    for (const button of document.querySelectorAll(".use-demo-account")) {
      button.addEventListener("click", () => {
        emailInput.value = button.dataset.email || "";
        passwordInput.value = button.dataset.password || "";
        if (status) {
          status.textContent = "Identifiants de démonstration insérés dans le formulaire.";
        }
        if (submit) submit.focus();
        else emailInput.focus();
      });
    }
  }

  function initChat() {
    const form = document.getElementById("chat-form");
    if (!form) return;
    const reduceMotion = Boolean(
      window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches
    );
    const messageInput = document.getElementById("message");
    const ticketInput = document.getElementById("ticket_id");
    const clientInput = document.getElementById("client_id");
    const submitButton = document.getElementById("chat-submit");
    const newButton = document.getElementById("new-conversation-btn");
    const thread = document.getElementById("conversation");
    const empty = document.getElementById("chat-empty");
    const statusEl = document.getElementById("chat-status");
    const errorEl = document.getElementById("chat-error");
    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    const csrfToken = csrfMeta ? csrfMeta.content : "";
    let conversationId = null;

    function showError(message) {
      errorEl.textContent = message;
      errorEl.hidden = false;
    }

    function clearError() {
      errorEl.hidden = true;
      errorEl.textContent = "";
    }

    function hideEmpty() {
      if (empty && empty.parentNode) empty.parentNode.removeChild(empty);
    }

    for (const button of document.querySelectorAll(".example-question")) {
      button.addEventListener("click", () => {
        messageInput.value = button.dataset.example || "";
        if (ticketInput) ticketInput.value = button.dataset.ticket || "";
        if (clientInput) clientInput.value = "";
        messageInput.focus();
      });
    }

    if (newButton) {
      newButton.addEventListener("click", () => {
        conversationId = null;
        clearError();
        thread.replaceChildren();
        thread.appendChild(empty);
        newButton.hidden = true;
        messageInput.value = "";
        if (ticketInput) ticketInput.value = "";
        if (clientInput) clientInput.value = "";
        statusEl.textContent = "Nouvelle conversation.";
        messageInput.focus();
      });
    }

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      clearError();
      const message = messageInput.value.trim();
      if (!message) {
        showError("Saisissez un message avant d'envoyer la demande.");
        messageInput.focus();
        return;
      }
      const ticketId = ticketInput ? ticketInput.value.trim() : "";
      const clientId = clientInput ? clientInput.value.trim() : "";

      hideEmpty();
      const userBubble = el("article", "message message-user");
      userBubble.appendChild(el("div", "message-role", "Vous"));
      userBubble.appendChild(el("p", "message-text", message));
      thread.appendChild(userBubble);

      const pending = el("article", "message message-assistant message-pending");
      pending.appendChild(el("p", "message-text", "Traitement de la demande en cours…"));
      thread.appendChild(pending);
      pending.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "nearest" });

      submitButton.disabled = true;
      submitButton.textContent = "Envoi…";
      statusEl.textContent = "Traitement de la demande en cours.";
      if (newButton) newButton.hidden = true;

      try {
        const response = await fetch("/ui/chat", {
          method: "POST",
          credentials: "same-origin",
          headers: {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-CSRF-Token": csrfToken,
          },
          body: JSON.stringify({
            message: message,
            conversation_id: conversationId,
            ticket_id: ticketId || null,
            client_id: clientId || null,
          }),
        });
        if (response.status === 401) {
          window.location.href = `/ui/login?next=${encodeURIComponent("/ui/chat")}`;
          return;
        }
        let payload = null;
        try {
          payload = await response.json();
        } catch (_jsonError) {
          payload = null;
        }
        if (!response.ok) {
          const detail = payload && typeof payload.detail === "string"
            ? payload.detail
            : `La demande a échoué (code ${response.status}).`;
          throw new Error(detail);
        }
        pending.remove();
        conversationId = payload.conversation_id;
        const answerCard = buildAssistantMessage(payload);
        thread.appendChild(answerCard);
        if (newButton) newButton.hidden = false;
        messageInput.value = "";
        if (ticketInput) ticketInput.value = "";
        if (clientInput) clientInput.value = "";
        statusEl.textContent = "Réponse reçue.";
        answerCard.focus();
      } catch (error) {
        pending.remove();
        showError(error instanceof Error ? error.message : "Erreur inconnue.");
        statusEl.textContent = "La demande n'a pas abouti.";
      } finally {
        submitButton.disabled = false;
        submitButton.textContent = "Envoyer la demande";
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    initTheme();
    initSidebar();
    initCommandMenu();
    initDemoAccounts();
    initChat();
  });
})();
