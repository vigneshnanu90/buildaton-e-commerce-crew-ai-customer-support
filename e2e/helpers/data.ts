import { execFileSync } from "node:child_process";
import path from "node:path";
import ExcelJS from "exceljs";
import { BACKEND, DATA_DIR, PYTHON } from "./env";

/** Restore the sample data (200 products; Vignesh: 16 orders, 2 cart items; 50 FAQs;
 * no learned answers, tickets, uploads or safety-log rows). */
export function resetData(): void {
  execFileSync(PYTHON, ["scripts/seed_data.py", "--reset"], {
    cwd: BACKEND,
    env: { ...process.env, DATA_DIR, PYTHONIOENCODING: "utf-8" },
    stdio: "pipe",
  });
}

export type SheetRow = Record<string, unknown>;

/** Read one sheet of a workbook in the e2e data folder straight from disk, as header -> value rows. */
export async function readSheet(book: "orders.xlsx" | "cart.xlsx" | "escalations.xlsx" | "safety_log.xlsx", sheet: string): Promise<SheetRow[]> {
  const wb = new ExcelJS.Workbook();
  await wb.xlsx.readFile(path.join(DATA_DIR, book));
  const ws = wb.getWorksheet(sheet);
  if (!ws) throw new Error(`${book} has no sheet ${sheet}`);
  const headers: string[] = [];
  ws.getRow(1).eachCell((c, i) => { headers[i] = String(c.value); });
  const rows: SheetRow[] = [];
  ws.eachRow((row, n) => {
    if (n === 1) return;
    const r: SheetRow = {};
    headers.forEach((h, i) => { if (h) r[h] = row.getCell(i).value; });
    if (Object.values(r).some((v) => v !== null && v !== undefined)) rows.push(r);
  });
  return rows;
}

/** Text of the learned-answers FAQ document (empty if nothing was learned yet). */
export function learnedFaqPath(): string {
  return path.join(DATA_DIR, "faqs", "learned_faq.md");
}

/** The rows of the cart sheet. */
export async function cartRows(): Promise<SheetRow[]> {
  return readSheet("cart.xlsx", "cart");
}
