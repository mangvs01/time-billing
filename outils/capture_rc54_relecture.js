// Pilote Playwright de capture_rc54_relecture.py : VUE (mobile | bureau) ; la base Fin d'année est préparée par le script Python (données inventées).
const { chromium } = require('playwright');
const e = process.env;
(async () => {
  const b = await chromium.launch();
  const [nom, w, h] = e.VUE === 'bureau' ? ['1280', 1280, 900] : ['390', 390, 844];
  const ctx = await b.newContext({ viewport: { width: w, height: h } }); const p = await ctx.newPage();
  await p.goto(e.BASE + '/login'); await p.fill('input[name=username]', e.USER_NAME); await p.fill('input[name=password]', e.PASS); await p.click('button'); await p.waitForLoadState();
  const snap = async (s) => p.screenshot({ path: `${e.OUT}/${nom}-${s}.png`, fullPage: true });
  await p.goto(e.BASE + '/fin-annee/relecture'); await snap('1-ecarts');
  await p.goto(e.BASE + '/fin-annee/relecture?filtre=tous'); await snap('2-tous');
  if (e.VUE === 'bureau') {
    await p.goto(e.BASE + '/fin-annee/relecture');
    p.on('dialog', d => d.accept());
    await p.locator('#tableRelecture tr', { hasText: 'Gérance Fictive SA' }).first().locator('button').click(); await p.waitForLoadState(); await snap('3-classe-comme-la-fiduciaire');
  }
  await ctx.close(); await b.close();
})().catch(x => { console.error(x.message); process.exit(1); });
