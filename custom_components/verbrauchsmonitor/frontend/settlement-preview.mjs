import { actionFromKey, installFlowDiscovery, labels } from "./flow-navigation.mjs?v=r0255";
import { compactContractPriceCheckbox } from "./contract-price-layout.mjs?v=r0255";

/* Replace this integration's result link with a button in HA's Markdown output. */
(() => {
  const rendererUrl = new URL("settlement-pdf-renderer.mjs", import.meta.url);
  rendererUrl.search = new URL(import.meta.url).search;
  const selector = 'a[href*="/api/verbrauchsmonitor/settlement/"]';
  const watched = new WeakSet();

  async function openPreview(url, title, button) {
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
      dialog.append(status, footer);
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

      try {
        const inlinePath = url.pathname + "?mode=inline";
        const hass = document.querySelector("home-assistant")?.hass;
        if (!hass) throw new Error("Missing Home Assistant session");
        const signed = await hass.callWS({ type: "auth/sign_path", path: inlinePath });
        if (controller.signal.aborted) return;
        const response = await fetch(signed.path, { signal: controller.signal, cache: "no-store" });
        if (!response.ok || !response.headers.get("content-type")?.startsWith("application/pdf")) {
          throw new Error("PDF unavailable");
        }
        const blob = await response.blob();
        if (controller.signal.aborted) return;
        pdfUrl = URL.createObjectURL(blob);
        const filename = response.headers.get("content-disposition")?.match(/filename="(VerbrauchsMonitor-(?:JA|ZA)-(?:V|E|VE)-[0-9]{8}-[0-9]{4,}\.pdf)"/i)?.[1] || "VerbrauchsMonitor-Abrechnung.pdf";
        const save = actionFromKey(document, "save_settlement", german);
        save.addEventListener("click", () => {
          const download = document.createElement("a");
          download.href = pdfUrl;
          download.download = filename;
          download.click();
        });
        footer.append(save);
        const { loadSettlementPdf, renderSettlementPage } = await import(rendererUrl.href);
        const data = new Uint8Array(await blob.arrayBuffer());
        if (controller.signal.aborted) return;
        pdfTask = loadSettlementPdf(data);
        const pdf = await pdfTask.promise;
        const pages = document.createElement("section");
        pages.style.cssText = "max-height:75vh;overflow:auto;margin-top:12px;background:#eee";
        dialog.insertBefore(pages, footer);
        for (let number = 1; number <= pdf.numPages; number++) {
          const canvas = document.createElement("canvas");
          canvas.setAttribute("role", "img");
          canvas.setAttribute("aria-label", german ? `Seite ${number}` : `Page ${number}`);
          canvas.style.cssText = "display:block;width:100%;height:auto;margin-bottom:8px";
          await renderSettlementPage(pdf, number, canvas);
          if (controller.signal.aborted) return;
          pages.append(canvas);
        }
        status.remove();
      } catch {
        if (!controller.signal.aborted) {
          status.textContent = german ? "Abrechnung konnte nicht geladen werden. Schließe die Vorschau und versuche es erneut."
            : "Could not load the settlement. Close the preview and try again.";
        }
      }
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
