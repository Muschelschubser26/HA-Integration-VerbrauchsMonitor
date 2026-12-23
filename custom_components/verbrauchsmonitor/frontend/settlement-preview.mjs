// Propagate the entry module's release query to the actual dialog adapter.
// A fixed dependency query can leave the old adapter in a browser's module
// cache even though the outer integration resource was updated.
function releaseModule(name) {
  const url = new URL(name, import.meta.url);
  url.search = new URL(import.meta.url).search;
  return url.href;
}
const { actionFromKey, installFlowDiscovery, labels } = await import(releaseModule("./flow-navigation.mjs"));

/* Replace this integration's result link with a button in HA's Markdown output. */
(() => {
  const rendererUrl = releaseModule("./settlement-pdf-renderer.mjs");
  const selector = 'a[href*="/api/verbrauchsmonitor/settlement/"]';
  const watched = new WeakSet();

  async function openPreview(url, title, button, ids = []) {
    const german = url.pathname.endsWith("/de");
      if (button.disabled) return;
      button.disabled = true;

      const dialog = document.createElement("dialog");
      dialog.setAttribute("aria-label", title);
      dialog.style.cssText = "box-sizing:border-box;width:min(94vw,900px);max-width:94vw;border:0;border-radius:12px;padding:12px;background:var(--card-background-color,white);color:var(--primary-text-color,black)";
      const close = actionFromKey(document, "close", german);
      const footer = document.createElement("div");
      footer.style.cssText = "display:flex;justify-content:flex-end;flex-wrap:wrap;gap:8px;margin-top:12px";
      footer.append(close);
      close.addEventListener("click", () => dialog.close());
      const status = document.createElement("p");
      status.setAttribute("role", "status");
      status.textContent = german ? "Abrechnung wird geladen …" : "Loading settlement …";
      const header = document.createElement("div");
      header.style.cssText = "display:flex;justify-content:flex-end;align-items:center";
      const pager = document.createElement("div");
      pager.style.cssText = "display:flex;align-items:center;gap:8px;border:1px solid var(--divider-color,#aaa);border-radius:8px;padding:3px";
      let position = ids.indexOf(decodeURIComponent(url.pathname.split("/").at(-2)));
      const previous = document.createElement("button"), next = document.createElement("button"), counter = document.createElement("span");
      for (const [control, text, label] of [[previous,"‹",german?"Ältere Abrechnung":"Older statement"],[next,"›",german?"Neuere Abrechnung":"Newer statement"]]) {
        control.type="button";control.textContent=text;control.setAttribute("aria-label",label);
        control.style.cssText="font:inherit;font-size:22px;border:0;background:transparent;color:inherit;padding:0 10px;cursor:pointer";
      }
      pager.append(previous,counter,next);header.append(pager);
      // Archive navigation and PDF page navigation are independent.
      if (position < 0 || ids.length < 2) pager.style.display = "none";
      else pager.setAttribute("aria-label", german ? "Abrechnungen" : "Statements");
      const pagePager = document.createElement("div");
      pagePager.style.cssText = "display:none;align-items:center;gap:8px;margin-left:12px";
      const pagePrevious = previous.cloneNode(true), pageNext = next.cloneNode(true);
      const pageCounter = document.createElement("span");
      pageCounter.setAttribute("aria-live", "polite");
      pagePrevious.setAttribute("aria-label", german ? "Vorherige Seite" : "Previous page");
      pageNext.setAttribute("aria-label", german ? "Nächste Seite" : "Next page");
      pagePager.append(pagePrevious, pageCounter, pageNext);
      header.append(pagePager);
      dialog.append(header,status, footer);
      document.body.append(dialog);

      const controller = new AbortController();
      let pdfUrl, pdfTask;
      dialog.addEventListener("close", () => {
        controller.abort();
        if (pdfTask) void pdfTask.destroy().catch(() => {});
        if (pdfUrl) URL.revokeObjectURL(pdfUrl);
        dialog.remove();
        button.disabled = false;
        button.focus();
      }, { once: true });
      dialog.showModal();

      const nav = document.createElement("div");
      nav.style.cssText = "display:flex;gap:8px;flex-wrap:wrap";
      nav.setAttribute("role", "group");
      nav.setAttribute("aria-label", german ? "Messrichtung" : "Billing direction");
      dialog.insertBefore(nav, status);
      let pages, save, pdf, renderPage, currentPage = 0, pageCount = 0, loading = false;
      function refreshPages() {
        pagePager.style.display = pageCount > 0 && currentPage > 0 ? "flex" : "none";
        pageCounter.textContent = currentPage > 0 ? `${currentPage} / ${pageCount}` : "";
        pagePrevious.disabled = loading || currentPage <= 1;
        pageNext.disabled = loading || currentPage >= pageCount;
        for (const b of [pagePrevious, pageNext]) b.style.opacity = b.disabled ? "0.4" : "1";
      }
      async function showPage(number) {
        const canvas = document.createElement("canvas");
        canvas.setAttribute("role", "img");
        canvas.setAttribute("aria-label", german ? `Seite ${number}` : `Page ${number}`);
        canvas.style.cssText = "display:block;width:100%;height:auto";
        await renderPage(pdf, number, canvas);
        if (controller.signal.aborted) return;
        pages.replaceChildren(canvas);
        pages.scrollTop = 0;
        currentPage = number;
      }
      async function movePage(delta) {
        const number = currentPage + delta;
        if (loading || !pdf || number < 1 || number > pageCount) return;
        loading = true; refreshPager(); refreshPages();
        for (const control of nav.children) control.disabled = true;
        try {
          await showPage(number);
          status.remove();
        } catch {
          if (!controller.signal.aborted) {
            status.textContent = german ? "Seite konnte nicht geladen werden." : "Could not load page.";
            dialog.insertBefore(status, pages);
          }
        } finally {
          loading = false; refreshPager(); refreshPages();
          for (const control of nav.children) control.disabled = false;
        }
      }
      pagePrevious.addEventListener("click", () => void movePage(-1));
      pageNext.addEventListener("click", () => void movePage(1));
      const refreshPager = () => {
        counter.textContent = position >= 0 && ids.length > 1 ? `${german ? "Abrechnung" : "Statement"} ${position+1} / ${ids.length}` : "";
        previous.disabled=loading||position<=0; next.disabled=loading||position>=ids.length-1;
        for (const b of [previous,next]) b.style.opacity=b.disabled?"0.4":"1";
      };
      function move(delta) {
        if(loading || position+delta<0 || position+delta>=ids.length) return;
        position+=delta;
        url=new URL(`/api/verbrauchsmonitor/settlement/${encodeURIComponent(ids[position])}/${german?"de":"en"}?mode=preview`,url.origin);
        void display();
      }
      previous.addEventListener("click",()=>move(-1));next.addEventListener("click",()=>move(1));refreshPager();
      async function display(direction = "") {
        if (loading || controller.signal.aborted) return;
        loading = true; currentPage = 0; pageCount = 0; pdf = undefined; refreshPager(); refreshPages();
        for (const control of nav.children) control.disabled = true;
        if (pages) pages.remove();
        if (save) save.remove();
        if (pdfTask) { await pdfTask.destroy().catch(() => {}); pdfTask = undefined; }
        if (pdfUrl) { URL.revokeObjectURL(pdfUrl); pdfUrl = undefined; }
        if (controller.signal.aborted) return;
        status.textContent = german ? "Abrechnung wird geladen …" : "Loading settlement …";
        if (!status.isConnected) dialog.insertBefore(status, footer);
        try {
          const inlinePath = url.pathname + "?mode=inline" + (direction ? "&direction=" + encodeURIComponent(direction) : "");
          const hass = document.querySelector("home-assistant")?.hass;
          if (!hass) throw new Error("Missing Home Assistant session");
          const signed = await hass.callWS({ type: "auth/sign_path", path: inlinePath });
          if (controller.signal.aborted) return;
          const response = await fetch(signed.path, { signal: controller.signal, cache: "no-store" });
          if (!response.ok || !response.headers.get("content-type")?.startsWith("application/pdf")) throw new Error("PDF unavailable");
          const available = (response.headers.get("X-VM-Settlement-Directions") || "").split(",").filter(d => d === "consumption" || d === "feed_in");
          const selected = response.headers.get("X-VM-Settlement-Direction");
          nav.replaceChildren();
          if (available.length === 2) {
            for (const d of available) {
              const control = document.createElement("button");
              control.type = "button";
              control.textContent = d === "consumption" ? (german ? "Verbrauch" : "Consumption") : (german ? "Einspeisung" : "Feed-in");
              control.setAttribute("aria-pressed", String(d === selected));
              control.style.cssText = "font:inherit;padding:8px 14px;border:1px solid var(--divider-color,#aaa);border-radius:8px;color:var(--primary-text-color);background:var(--card-background-color)";
              if (d === selected) control.style.fontWeight = "bold";
              control.disabled = true;
              control.addEventListener("click", () => { if (d !== selected) void display(d); });
              nav.append(control);
            }
          }
          const blob = await response.blob();
          if (controller.signal.aborted) return;
          pdfUrl = URL.createObjectURL(blob);
          const filename = response.headers.get("content-disposition")?.match(/filename="(VerbrauchsMonitor-(?:JA|ZA|HA)-(?:V|E|VE)-[0-9]{8}-[0-9]{4,}\.pdf)"/i)?.[1] || "VerbrauchsMonitor-Abrechnung.pdf";
          const { loadSettlementPdf, renderSettlementPage } = await import(rendererUrl);
          const data = new Uint8Array(await blob.arrayBuffer());
          if (controller.signal.aborted) return;
          pdfTask = loadSettlementPdf(data);
          pdf = await pdfTask.promise;
          if (controller.signal.aborted) return;
          renderPage = renderSettlementPage;
          pageCount = pdf.numPages;
          if (!Number.isInteger(pageCount) || pageCount < 1) throw new Error("Empty PDF");
          pages = document.createElement("section");
          pages.style.cssText = "max-height:75vh;overflow:auto;margin-top:12px;background:#eee";
          dialog.insertBefore(pages, footer);
          await showPage(1);
          if (controller.signal.aborted) return;
          save = actionFromKey(document, "save_settlement", german);
          save.addEventListener("click", () => {
            const download = document.createElement("a");
            download.href = pdfUrl;
            download.download = filename;
            download.click();
          });
          footer.insertBefore(save, close);
          status.remove();
        } catch {
          if (!controller.signal.aborted) {
            status.textContent = german ? "Abrechnung konnte nicht geladen werden. Schließe die Vorschau und versuche es erneut."
              : "Could not load the settlement. Close the preview and try again.";
          }
        } finally {
          loading = false;refreshPager();refreshPages();
          for (const control of nav.children) control.disabled = false;
        }
      }
      await display(url.searchParams.get("direction") || "");
  }

  function replacePreviewLink(anchor) {
    const url = new URL(anchor.href);
    if (url.origin !== location.origin || !/^\/api\/verbrauchsmonitor\/settlement\/[^/]+\/(de|en)$/.test(url.pathname)
        || url.searchParams.get("mode") !== "preview") return;

    const german = url.pathname.endsWith("/de");
    const title = labels[german ? "de" : "en"].open_settlement;
    const button = actionFromKey(document, "open_settlement", german, "primary");
    button.addEventListener("click", event => {
      event.preventDefault(); event.stopPropagation();
      void openPreview(url, title, button);
    });
    anchor.replaceWith(button);
  }

  // Scoped show-dialog discovery; administrator permission is checked by installFlowDiscovery.
  installFlowDiscovery(openPreview);
})();
