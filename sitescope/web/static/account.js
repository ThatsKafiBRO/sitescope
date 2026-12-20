// Sends each form as JSON to its endpoint and shows the answer of the server.
// The token of a mailed link is after the "#", so it is read here and nowhere else.
const token = new URLSearchParams(location.hash.slice(1)).get("token");
for (const part of document.querySelectorAll("[data-with-token]")) part.hidden = !token;
for (const part of document.querySelectorAll("[data-without-token]")) part.hidden = Boolean(token);
for (const form of document.querySelectorAll("form[data-api]")) {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(form));
    if ("token" in form.dataset) fields.token = token || "";
    let ok = false;
    let detail;
    try {
      const response = await fetch(form.dataset.api, {
        method: form.dataset.method || "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(fields),
      });
      ok = response.ok;
      if (response.status !== 204) detail = (await response.json()).detail;
    } catch {
      // No connection or no JSON answer: the fixed message below.
    }
    if (ok && form.dataset.next) {
      location.assign(form.dataset.next);
      return;
    }
    // Only the server's own wording is shown; it never tells who has an account.
    const said = typeof detail === "string";
    const status = form.querySelector("[data-status]");
    status.dataset.state = ok ? "ok" : "error"; // picks the look of the box
    status.textContent = ok
      ? (said ? detail : "Tamamlandı.")
      : "Hata: " + (said ? detail : "İstek tamamlanamadı. Bilgileri denetleyip yeniden deneyin.");
  });
}
