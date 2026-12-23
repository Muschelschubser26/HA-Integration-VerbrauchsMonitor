function releaseModule(name) {
  const url = new URL(name, import.meta.url);
  url.search = new URL(import.meta.url).search;
  return url.href;
}
const { getDocument, GlobalWorkerOptions } = await import(releaseModule("./pdfjs/pdf.min.mjs"));
GlobalWorkerOptions.workerSrc = releaseModule("./pdfjs/pdf.worker.min.mjs");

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
  try {
    await page.render({ canvas, canvasContext: canvas.getContext("2d"), viewport }).promise;
  } finally {
    page.cleanup();
  }
}
