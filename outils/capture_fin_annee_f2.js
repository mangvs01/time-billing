// Pilote Playwright de capture_fin_annee_f2.py : même parcours à 390 ou 1280 px selon VUE (mobile | bureau).
const { chromium } = require('playwright');
const e = process.env;
(async () => {
  const b = await chromium.launch();
  for (const [nom, w, h] of [e.VUE === 'bureau' ? ['bureau-1280', 1280, 900] : ['mobile-390', 390, 844]]) {
    const ctx = await b.newContext({ viewport: { width: w, height: h } }); const p = await ctx.newPage();
    await p.goto(e.BASE + '/login'); await p.fill('input[name=username]', e.USER_NAME); await p.fill('input[name=password]', e.PASS); await p.click('button'); await p.waitForLoadState();
    const snap = async (s, plein = true) => p.screenshot({ path: `${e.OUT}/${nom}-${s}.png`, fullPage: plein });
    await p.goto(e.BASE + '/fin-annee/paiements'); await snap('1-sans-releve');
    await p.goto(e.BASE + '/fin-annee'); await p.fill('#ibanAttendu', e.IBAN); await p.click('form[action$="/compte"] button'); await p.waitForLoadState();
    await p.setInputFiles('#fichierReleve', e.WORK + '/releve.xml'); await p.click('form[action$="/importer"] button'); await p.waitForLoadState();
    await p.goto(e.BASE + '/fin-annee/paiements'); await snap('2-a-rapprocher'); await snap('2b-haut', false);
    await p.click('#formAuto button'); await p.waitForLoadState(); await snap('3-apres-automatique');
    const ouvre = p.locator('#listeAFaire details summary').first(); await ouvre.click(); await snap('4-choix-a-la-main');
    await p.goto(e.BASE + '/'); await snap('5-menu-pictogramme', false);
    await ctx.close();
  }
  await b.close();
})().catch(x => { console.error(x.message); process.exit(1); });
