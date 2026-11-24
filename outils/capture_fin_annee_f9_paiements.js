// Variante F9 : Vue d'ensemble avec des paiements groupés/partiels non rapprochés (jeu F2), encadré et lien en tête de page.
const { chromium } = require('playwright');
const e = process.env;
(async () => {
  const b = await chromium.launch();
  for (const [nom, w, h] of [e.VUE === 'bureau' ? ['bureau-1280', 1280, 900] : ['mobile-390', 390, 844]]) {
    const ctx = await b.newContext({ viewport: { width: w, height: h } }); const p = await ctx.newPage();
    await p.goto(e.BASE + '/login'); await p.fill('input[name=username]', e.USER_NAME); await p.fill('input[name=password]', e.PASS); await p.click('button'); await p.waitForLoadState();
    await p.goto(e.BASE + '/fin-annee'); await p.fill('#ibanAttendu', e.IBAN); await p.click('form[action$="/compte"] button'); await p.waitForLoadState();
    await p.setInputFiles('#fichierReleve', e.WORK + '/releve.xml'); await p.click('form[action$="/importer"] button'); await p.waitForLoadState();
    await ctx.request.post(e.BASE + '/fin-annee/paiements/auto', { form: {} });
    await p.goto(e.BASE + '/fin-annee/vue-ensemble?annee=2026');
    if (!(await p.locator('#ensPaiements').count())) throw new Error('encadré absent');
    await p.screenshot({ path: `${e.OUT}/${nom}-6-vue-ensemble-paiements-non-rapproches.png`, fullPage: true });
    await p.click('#ensPaiementsLien'); await p.waitForLoadState(); console.log(nom, 'lien ->', p.url());
    await ctx.close();
  }
  await b.close();
})().catch(x => { console.error(x.message); process.exit(1); });
