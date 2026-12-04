/**
 * Native export utilities for SVG, PNG and JSON without external libraries.
 */
import { echarts } from "../chart/echarts";

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  try {
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
  } finally {
    a.remove();
    URL.revokeObjectURL(url);
  }
}

/**
 * Render an ECharts option off-screen and download it as SVG or PNG. The live
 * chart is canvas and may be hidden on the Table tab, so the export draws its
 * own fixed-size copy instead of reading the screen.
 */
export function exportChartImage(
  option: unknown,
  theme: "fm-light" | "fm-dark",
  format: "svg" | "png",
  filename: string,
  width = 640,
  height = 360
) {
  const host = document.createElement("div");
  host.style.cssText = `position:fixed;left:-10000px;top:0;width:${width}px;height:${height}px`;
  document.body.appendChild(host);
  const chart = echarts.init(host, theme, { renderer: "svg", width, height });
  try {
    chart.setOption(option as any, true);
    const svg = chart.renderToSVGString();
    const svgBlob = new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
    if (format === "svg") {
      downloadBlob(svgBlob, filename);
      return;
    }
    const url = URL.createObjectURL(svgBlob);
    const img = new Image();
    img.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = width * 2;
      canvas.height = height * 2;
      const ctx = canvas.getContext("2d");
      if (ctx) {
        ctx.scale(2, 2);
        ctx.drawImage(img, 0, 0, width, height);
        canvas.toBlob((blob) => {
          if (blob) downloadBlob(blob, filename);
        }, "image/png");
      }
      URL.revokeObjectURL(url);
    };
    img.onerror = () => URL.revokeObjectURL(url);
    img.src = url;
  } finally {
    chart.dispose();
    host.remove();
  }
}

export function exportJson(data: unknown, filename: string) {
  const jsonStr = JSON.stringify(data, null, 2);
  const blob = new Blob([jsonStr], { type: "application/json" });
  downloadBlob(blob, filename);
}
