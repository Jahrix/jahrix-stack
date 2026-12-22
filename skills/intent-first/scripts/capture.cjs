// Static, project-owned HTML only. Use the project's own tests for running apps.
const { existsSync, readFileSync } = require("node:fs");
const localBrowser = require("node:path").resolve(__dirname, "../../../browser");
if (!process.env.PLAYWRIGHT_BROWSERS_PATH && existsSync(localBrowser))
  process.env.PLAYWRIGHT_BROWSERS_PATH = localBrowser;
// Installed skill folders are copies on Windows, so Playwright is not above them.
const shared = require("node:path").resolve(__dirname, "../../../../.local/share/jahrix-stack/intent-first/node_modules/playwright");
const { chromium } = require(existsSync(shared) ? shared : "playwright");
const { join } = require("node:path");

async function capture(filename, out) {
  const body = readFileSync(filename);
  const browser = await chromium.launch({ chromiumSandbox: true });
  let failed = false;
  try {
    for (const [name, width, height] of [["mobile", 390, 844], ["desktop", 1280, 800]]) {
      const page = await browser.newPage({
        viewport: {width, height}, reducedMotion: "reduce", serviceWorkers: "block",
        javaScriptEnabled: false,
      });
      const url = "https://fixture.invalid/";
      let missing = false;
      await page.route("**/*", route => {
        if (route.request().url() === url && route.request().isNavigationRequest()) {
          return route.fulfill({contentType: "text/html",body,
            headers: {"Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; base-uri 'none'; form-action 'none'"}});
        }
        missing = true;
        return route.abort();
      });
      await page.goto(url);
      const issues = await page.evaluate(() => {
        const warnings = [];
        if (document.querySelector("script,iframe,object,embed,canvas,link[rel=stylesheet],img:not([src^='data:'])"))
          warnings.push("dynamic document needs the project renderer");
        if (document.documentElement.scrollWidth > innerWidth) warnings.push("horizontal overflow");
        if (!document.body.innerText.trim() && !document.querySelector("svg,canvas,img")) warnings.push("blank page");
        for (const e of document.querySelectorAll("button,a,input,select,[role=button]")) {
          const r = e.getBoundingClientRect();
          if (!r.width || !r.height) continue;
          if (r.x < -1 || r.right > innerWidth + 1 || e.scrollWidth > e.clientWidth + 1)
            warnings.push("clipped control");
        }
        return warnings;
      });
      if (missing) issues.push("external assets blocked, use the project's real renderer");
      await page.screenshot({path:join(out,name+".png"),fullPage:true,animations:"disabled"});
      console.log(name, issues.join(", ") || "layout checks passed",join(out,name+".png"));
      failed ||= issues.length > 0;
      await page.close();
    }
  } finally {
    await browser.close();
  }
  if (failed) process.exitCode = 1;
}
capture(...process.argv.slice(2)).catch(e => {console.error(e.message);process.exitCode=1;});
