// Live audit progress: one panel per audit, filled from its event stream.
// After a lost connection the panel reads the audit's current state and listens again.
(() => {
  "use strict";

  const RETRY_MS = 2000;
  const STEPS = {
    queued: "Sırada bekliyor.",
    collect: "Sayfalar toplanıyor…",
    save: "Sonuç kaydediliyor…",
  };
  const RULE_STATUS = { not_applicable: "Uygulanamaz", error: "Hata" };
  const row = document.getElementById("satir");
  const ruleRow = document.getElementById("kural-satiri");

  // Turkish decimal comma, one decimal at most.
  const number = (value) => String(Math.round(value * 10) / 10).replace(".", ",");
  const points = (item) => `${number(item.score)} / ${number(item.max_score)}`;

  function watch(panel) {
    const id = panel.dataset.auditId;
    const status = panel.querySelector("[data-status]");
    const result = panel.querySelector("[data-result]");
    const address = `/api/audits/${encodeURIComponent(id)}`;
    let seen = 0; // number of the last event drawn
    let ended = false;
    let queued = false;
    let queueTimer;
    result.hidden = true;

    // The state picks the look of the status line: "", lost, failed or done.
    const say = (text, state = "") => {
      if (status.textContent !== text) status.textContent = text;
      status.dataset.state = state;
    };

    const stage = (step) => {
      for (const item of panel.querySelectorAll("[data-step]")) {
        if (item.dataset.step === step) item.setAttribute("aria-current", "step");
        else item.removeAttribute("aria-current");
      }
    };

    // Page text is untrusted: cells are filled as text, never as markup.
    function put(body, key, cells, state, template = row) {
      const line =
        body.querySelector(`[data-key="${CSS.escape(key)}"]`) ||
        body.appendChild(template.content.firstElementChild.cloneNode(true));
      line.dataset.key = key;
      if (state) line.dataset.state = state;
      cells.forEach((text, index) => {
        line.children[index].textContent = text;
      });
    }

    function finish(text, done) {
      ended = true;
      queued = false;
      say(text, done ? "done" : "failed");
      stage(done ? "done" : "");
      for (const bar of panel.querySelectorAll("[data-bar]")) bar.hidden = true;
      result.hidden = !done;
    }

    function drawQueue(position) {
      queued = true;
      stage("queued");
      say(position ? `Sırada bekliyor (${position}. sıra).` : STEPS.queued);
      clearTimeout(queueTimer);
      queueTimer = setTimeout(refreshQueue, RETRY_MS);
    }

    // No event tells that the line moved, so a waiting audit asks.
    async function refreshQueue() {
      if (!queued) return;
      try {
        const state = await (await fetch(address)).json();
        if (queued && state.status === "queued") drawQueue(state.position);
      } catch {
        // connect() reports a lost connection
      }
    }

    function listen() {
      const stream = new EventSource(`${address}/events`);
      const on = (name, draw) =>
        stream.addEventListener(name, (event) => {
          if (Number(event.lastEventId) <= seen) return; // replayed after a reconnect
          seen = Number(event.lastEventId);
          draw(JSON.parse(event.data));
        });

      on("step", (data) => {
        // Waiting is drawn with its number by connect(); a finished audit stays finished.
        if (data.step === "queued" || ended) return;
        queued = false;
        stage(data.step);
        say(STEPS[data.step] || "Denetim sürüyor…");
      });
      on("page", (data) => {
        const score = data.skipped ? `Atlandı: ${data.skipped}` : points(data);
        const state = data.skipped ? "skipped" : "scored";
        put(panel.querySelector("[data-pages]"), data.number, [data.number, data.url, score], state);
      });
      on("rule", (data) => {
        const outcome =
          data.status === "scored"
            ? `%${Math.round(data.ratio * 100)}`
            : RULE_STATUS[data.status] || data.status;
        put(panel.querySelector("[data-rules]"), data.rule_id, [data.rule_id, outcome, data.explanation], "", ruleRow);
      });
      on("done", () => {
        stream.close();
        finish("Denetim bitti.", true);
      });
      stream.addEventListener("error", (event) => {
        stream.close();
        if (event.data !== undefined) {
          // The audit's own error event; a lost connection carries no data.
          finish(`Denetim durdu: ${JSON.parse(event.data).message}`, false);
        } else if (!ended) {
          lost();
        }
      });
    }

    function lost() {
      queued = false;
      say("Bağlantı koptu; yeniden bağlanılıyor…", "lost");
      setTimeout(connect, RETRY_MS);
    }

    async function connect() {
      let response;
      let state;
      try {
        response = await fetch(address, { cache: "no-store" });
        state = response.ok ? await response.json() : null;
      } catch {
        return lost();
      }
      if (response.status === 404) return finish("Denetim bulunamadı.", false);
      if (!state) return lost();

      if (state.status === "failed") {
        return finish(`Denetim durdu: ${state.error || "bilinmeyen hata"}`, false);
      }
      if (state.status === "interrupted") {
        return finish("Denetim yarıda kaldı; yeniden başlatabilirsiniz.", false);
      }
      if (state.status === "done") {
        // The stored result is the truth; the stream below only adds what it still holds.
        const scores = new Map(state.result.scorecard.pages.map((page) => [page.url, page]));
        state.result.plan.pages.forEach((url, index) => {
          const scored = scores.has(url);
          const score = scored ? points(scores.get(url)) : "Atlandı";
          put(panel.querySelector("[data-pages]"), index + 1, [index + 1, url, score], scored ? "scored" : "skipped");
        });
        finish("Denetim bitti.", true);
      } else if (state.status === "queued") {
        drawQueue(state.position);
      } else {
        stage("collect");
        say("Denetim sürüyor…");
      }
      listen();
    }

    connect();
  }

  document.querySelectorAll("[data-audit-id]").forEach(watch);
})();
