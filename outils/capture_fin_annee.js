// Pilote Playwright de capture_fin_annee.py : même parcours à 390 ou 1280 px selon VUE (mobile | bureau), sur une base Fin d'année neuve à chaque fois.
const { chromium } = require('playwright');
const e = process.env;
(async () => {
  const b = await chromium.launch();
  for (const [nom, w, h] of [e.VUE === 'bureau' ? ['bureau-1280', 1280, 900] : ['mobile-390', 390, 844]]) {
    const ctx = await b.newContext({ viewport: { width: w, height: h } }); const p = await ctx.newPage();
    await p.goto(e.BASE + '/login'); await p.fill('input[name=username]', e.USER_NAME); await p.fill('input[name=password]', e.PASS); await p.click('button'); await p.waitForLoadState();
    const snap = async (s) => p.screenshot({ path: `${e.OUT}/${nom}-${s}.png`, fullPage: true });
    await p.goto(e.BASE + '/fin-annee'); await snap('1-vide');
    await p.fill('#ibanAttendu', e.IBAN); await p.click('form[action$="/compte"] button'); await p.waitForLoadState();
    await p.setInputFiles('#fichierReleve', e.WORK + '/casse.xml'); await p.click('form[action$="/importer"] button'); await p.waitForLoadState(); await snap('2-refuse');
    await p.setInputFiles('#fichierReleve', e.WORK + '/releve-octobre.xml'); await p.click('form[action$="/importer"] button'); await p.waitForLoadState(); await snap('3-importe');
    await p.setInputFiles('#fichierReleve', e.WORK + '/releve-octobre.xml'); await p.click('form[action$="/importer"] button'); await p.waitForLoadState(); await snap('4-deja-importe');
    await ctx.close();
  }
  await b.close();
})().catch(x => { console.error(x.message); process.exit(1); });
