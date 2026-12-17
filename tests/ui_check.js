// Visual check of the interface: opens the running application, walks through the main screens
// and saves screenshots. Usage:
//   python -m codemap examples/obchod --no-browser --port 8765
//   node tests/ui_check.js http://127.0.0.1:8765/ /tmp/shots [scale]
const { chromium } = require("playwright");

async function main() {
  const url = process.argv[2] || "http://127.0.0.1:8765/";
  const out = process.argv[3] || "shots";
  const scale = Number(process.argv[4]) || 1;
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: scale });
  const problems = [];
  page.on("console", (message) => { if (message.type() === "error") problems.push(message.text()); });
  page.on("pageerror", (error) => problems.push(String(error)));
  const shot = async (name) => {
    await page.waitForTimeout(350);
    await page.screenshot({ path: `${out}/${name}.png` });
    console.log("saved", name);
  };
  // A row of the level view is clicked by the id of its part.
  const body = (id) => page.locator(`.lv-open[data-id="${id}"]`).first().click();
  const level = (id) => page.waitForFunction((nodeId) => decodeURIComponent(location.hash) === `#/${nodeId}`, id);
  const steps = (process.argv[5] || "").split(",").filter(Boolean);
  const wants = (name) => !steps.length || steps.includes(name);

  await page.goto(url);
  await page.waitForSelector(".level .lv-open");
  if (wants("project")) await shot("01-project");
  await body("dir:obchod");
  await level("dir:obchod");
  if (wants("folder")) await shot("02-folder");
  await body("obchod/kosik.py");
  await level("obchod/kosik.py");
  if (wants("file")) await shot("03-file");
  await page.locator("#btn-up").click();
  await level("dir:obchod");
  if (wants("folder")) await shot("04-back");
  await page.goto(`${url}#/${encodeURIComponent("obchod/ceny.py::sleva_pro")}`);
  await page.waitForSelector(".ce-input");
  if (wants("code")) await shot("06-function");
  await page.locator(".tab", { hasText: "Řádek" }).click();
  await page.locator(".ce-input").click({ position: { x: 120, y: 70 } });
  if (wants("code")) await shot("07-line-help");
  // break the code: the save must be refused
  await page.locator(".ce-input").focus();
  await page.keyboard.press("Control+End");
  await page.keyboard.type("\n    return (1 + ");
  await page.locator(".btn.primary", { hasText: "Uložit" }).click();
  await page.waitForSelector(".problems.error");
  if (wants("code")) await shot("08-refused");
  await page.locator(".btn", { hasText: "Vrátit úpravy" }).click();
  await page.locator("#search").fill("Děkujeme");
  await page.waitForSelector(".search-row");
  if (wants("search")) await shot("09-search");
  await page.keyboard.press("Escape");
  await page.locator("#btn-help").click();
  if (wants("help")) await shot("10-help");
  await page.keyboard.press("Escape");
  // adding a new function through the dialog (the server must run on a throwaway copy of the project)
  if (wants("add")) {
    await page.goto(`${url}#/${encodeURIComponent("obchod/ceny.py")}`);
    await page.locator("#lv-add").click();
    await page.locator("#add-name").fill("Cena dopravy č. 2");
    await page.locator("#add-about").fill("Kolik stojí doprava.");
    await shot("12-add-dialog");
    await page.locator(".dlg .btn.primary", { hasText: "Přidat" }).click();
    await level("obchod/ceny.py::cena_dopravy_c_2");
    await page.waitForSelector(".ce-input");
    await shot("13-added");
  }
  await page.locator("#btn-theme").click();
  await page.goto(`${url}#/${encodeURIComponent("obchod/kosik.py::Kosik")}`);
  await level("obchod/kosik.py::Kosik");
  if (wants("dark")) await shot("11-dark-class");
  await page.locator("#btn-theme").click();
  console.log(problems.length ? `PROBLEMS:\n${problems.join("\n")}` : "no console errors");
  await browser.close();
  process.exit(problems.length ? 1 : 0);
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
