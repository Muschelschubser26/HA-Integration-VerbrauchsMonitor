import { getDocument, GlobalWorkerOptions } from "./pdfjs/pdf.min.mjs";

GlobalWorkerOptions.workerSrc = new URL("./pdfjs/pdf.worker.min.mjs", import.meta.url).href;

export function loadSettlementPdf(data) {
  return getDocument({
    data,
    standardFontDataUrl: new URL("./pdfjs/standard_fonts/", import.meta.url).href,
    useSystemFonts: false,
    isEvalSupported: false,
    useWasm: false,
  });
}

export async function renderSettlementPage(pdf, number, canvas) {
  const page = await pdf.getPage(number);
  const viewport = page.getViewport({ scale: 1.8 });
  canvas.width = Math.ceil(viewport.width);
  canvas.height = Math.ceil(viewport.height);
  await page.render({ canvas, canvasContext: canvas.getContext("2d"), viewport }).promise;
  page.cleanup();
}
