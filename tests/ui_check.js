// Check of the interface in a real browser: opens the running application, walks through the main screens,
// edits values, saves, and stores screenshots. The server must run on a throwaway copy of examples/obchod:
//   cp -r examples/obchod /tmp/obchod && python -m codemap /tmp/obchod --no-browser --port 8765
//   node tests/ui_check.js http://127.0.0.1:8765/ /tmp/shots [scale] [steps]
const { chromium } = require("playwright");

async function main() {
  const url = process.argv[2] || "http://127.0.0.1:8765/";
  const out = process.argv[3] || "shots";
  const scale = Number(process.argv[4]) || 1;
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: scale });
  failedPage = page;
  const problems = [];
  page.on("console", (message) => { if (message.type() === "error") problems.push(message.text()); });
  page.on("pageerror", (error) => problems.push(String(error)));
  const shot = async (name) => {
    await page.waitForTimeout(350);
    await page.screenshot({ path: `${out}/${name}.png` });
    console.log("saved", name);
  };
  const expect = async (condition, text) => {
    if (!(await condition)) problems.push(`EXPECTED: ${text}`);
  };
  // A row of the level view is clicked by the id of its part.
  const body = (id) => page.locator(`.lv-open[data-id="${id}"]`).first().click();
  const level = (id) => page.waitForFunction((nodeId) => decodeURIComponent(location.hash).split("?")[0] === `#/${nodeId}`, id);
  const open = async (id) => {
    await page.goto(`${url}#/${encodeURIComponent(id)}`);
    await level(id);
    await page.waitForSelector(".ce-input");
    await page.waitForFunction((name) => document.querySelector(".ed-head h2").textContent.startsWith(name), id.split("::").pop().split(".").pop());
    await page.waitForSelector(".val-row, .guide-body .muted");
  };
  const valueField = (name) => page.locator(".val-row", { has: page.locator(".val-label code", { hasText: name }) }).locator(".val-field").first();
  const save = () => page.locator(".ed-bar .btn.primary", { hasText: "Uložit" }).click();
  const steps = (process.argv[5] || "").split(",").filter(Boolean);
  const wants = (name) => !steps.length || steps.includes(name);

  await page.goto(url);
  await page.waitForSelector(".level .lv-open");
  await page.waitForSelector(".lv-status .tests .btn");
  if (wants("project")) await shot("01-project");
  await body("dir:obchod");
  await level("dir:obchod");
  if (wants("folder")) await shot("02-folder");
  await body("obchod/kosik.py");
  await level("obchod/kosik.py");
  if (wants("file")) await shot("03-file");
  await page.locator("#btn-up").click();
  await level("dir:obchod");

  if (wants("code")) {
    // a function: its values, the explanation of a line, its surroundings
    await open("obchod/ceny.py::sleva_pro");
    await shot("04-function");
    await page.locator(".tab", { hasText: "Řádek" }).click();
    await page.locator(".ce-input").click({ position: { x: 160, y: 70 } });
    await page.waitForSelector(".line-part");
    await shot("05-line");
    await page.locator(".tab", { hasText: "Okolí" }).click();
    await page.waitForSelector(".around-row");
    await shot("06-around");
    await page.locator(".tab", { hasText: "Hodnoty" }).click();
    // an error in the notation is never saved
    await page.locator(".ce-input").focus();
    await page.keyboard.press("Control+End");
    await page.keyboard.type("\n    return (1 + ");
    await save();
    await page.waitForSelector(".problems.error");
    await expect(page.locator(".problems.error .btn").count().then((count) => count === 0), "an error cannot be confirmed");
    await shot("07-refused");
    await page.locator(".btn", { hasText: "Vrátit úpravy" }).click();
  }

  if (wants("values")) {
    // a text shown by the program: the edit is described, saved, and the receipt says what was checked
    await open("obchod/nastaveni.py::NAZEV_OBCHODU");
    const field = valueField("NAZEV_OBCHODU");
    await field.fill("Obchod Na Rohu");
    await page.waitForSelector(".ed-status .note .fact.lead");
    await shot("08-text-edit");
    await save();
    await page.waitForSelector(".note.saved");
    await expect(page.locator(".note.saved").innerText().then((text) => text.includes("Obchod Na Rohu")), "the receipt names the new text");
    await expect(page.locator(".note.saved").innerText().then((text) => text.includes("Načtení programu: Načetl")), "the receipt gives the result of the load check");
    await shot("09-receipt");
    // a number, and the tests that guard it
    await open("obchod/nastaveni.py::SLEVA_PROCENT");
    await valueField("SLEVA_PROCENT").fill("7");
    await save();
    await page.waitForSelector(".note.saved");
    await page.locator(".note.saved .btn", { hasText: "Spustit" }).first().click();
    await page.waitForSelector(".note.saved .tests .fact.warn, .note.saved .tests .fact.good", { timeout: 60000 });
    await expect(page.locator(".note.saved .tests .fact.warn").count().then((count) => count > 0), "a test that guarded the old number reports another result");
    await shot("10-tests");
    await page.locator(".note.saved .btn", { hasText: "Vrátit toto uložení" }).click();
    await page.locator(".dlg .btn.danger").click();
    await page.waitForSelector(".note.saved", { state: "detached" });
    await page.waitForSelector(".val-row");
    await expect(valueField("SLEVA_PROCENT").inputValue().then((value) => value === "5"), "the save was taken back");
  }

  if (wants("twins")) {
    // a key that other code looks for: the field is locked, the save warns and offers the other place
    await open("obchod/nastaveni.py::DOPRAVA");
    await page.waitForSelector(".val-row.locked");
    const row = page.locator(".val-row.locked").first();
    await expect(page.locator(".val-row.locked").count().then((count) => count === 1), "only the key used elsewhere is locked");
    await row.locator(".linkish", { hasText: "Odemknout" }).click();
    await page.locator('.val-row[data-line="30"] textarea.val-field').fill("poštou do ruky");
    await page.waitForSelector(".ed-status .twin");
    await save();
    await page.waitForSelector(".problems.warning .place input");
    await shot("11-twin-warning");
    await page.locator(".problems.warning .place input").first().check();
    await page.locator(".problems.warning .btn.primary").click();
    await page.waitForSelector(".note.saved");
    await expect(page.locator(".note.saved").innerText().then((text) => text.includes("aplikace.py")), "the receipt names the other changed place");
    await shot("12-twin-saved");
    // a new item of a list
    await open("obchod/nastaveni.py::ZPUSOBY_PLATBY");
    await page.locator(".item-add input").last().fill("převodem");
    await page.locator(".item-add .btn").click();
    await page.waitForSelector(".ed-status .note .fact.lead");
    await shot("13-item-added");
    await save();
    await page.waitForSelector(".note.saved");
  }

  if (wants("search")) {
    await page.locator("#search").fill("Děkujeme");
    await page.waitForSelector(".search-row");
    await shot("14-search");
    await page.keyboard.press("Escape");
  }
  if (wants("help")) {
    await page.locator("#btn-help").click();
    await page.waitForSelector(".dlg .terms");
    await shot("15-terms");
    await page.keyboard.press("Escape");
    await open("obchod/ceny.py::sleva_pro");
    await page.locator("#ed-brief").click();
    await page.locator("#brief-wish").fill("Sleva se má počítat už od 800 Kč, ale jen ve středu.");
    await page.waitForFunction(() => document.querySelector(".brief-text").value.includes("jen ve středu"));
    await shot("16-brief");
    await page.keyboard.press("Escape");
  }
  // adding a new function through the dialog
  if (wants("add")) {
    await page.goto(`${url}#/${encodeURIComponent("obchod/ceny.py")}`);
    await page.locator("#lv-add").click();
    await page.locator("#add-name").fill("Cena balného č. 2");
    await page.locator("#add-about").fill("Kolik stojí balné.");
    await shot("17-add-dialog");
    await page.locator(".dlg .btn.primary", { hasText: "Přidat" }).click();
    await level("obchod/ceny.py::cena_balneho_c_2");
    await page.waitForSelector(".ce-input");
    await shot("18-added");
  }
  if (wants("dark")) {
    await page.locator("#btn-theme").click();
    await open("obchod/uctenka.py::pozdrav");
    await shot("19-dark");
    await page.locator("#btn-theme").click();
  }
  console.log(problems.length ? `PROBLEMS:\n${problems.join("\n")}` : "no console errors");
  await browser.close();
  process.exit(problems.length ? 1 : 0);
}

let failedPage = null;
main().catch(async (error) => {
  console.error(error);
  // what was on the screen when a step did not happen
  if (failedPage) await failedPage.screenshot({ path: `${process.argv[3] || "shots"}/99-failed.png` }).catch(() => {});
  process.exit(1);
});
