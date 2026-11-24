// Pilote Playwright de capture_fin_annee_f3.py : même parcours à 390 ou 1280 px selon VUE (mobile | bureau).
const { chromium } = require('playwright');
const e = process.env;
(async () => {
  const b = await chromium.launch();
  for (const [nom, w, h] of [e.VUE === 'bureau' ? ['bureau-1280', 1280, 900] : ['mobile-390', 390, 844]]) {
    const ctx = await b.newContext({ viewport: { width: w, height: h } }); const p = await ctx.newPage();
    await p.goto(e.BASE + '/login'); await p.fill('input[name=username]', e.USER_NAME); await p.fill('input[name=password]', e.PASS); await p.click('button'); await p.waitForLoadState();
    const snap = async (s, plein = true) => p.screenshot({ path: `${e.OUT}/${nom}-${s}.png`, fullPage: plein });
    await p.goto(e.BASE + '/fin-annee/comptes'); await snap('1-sans-mouvement');
    await p.goto(e.BASE + '/fin-annee'); await p.fill('#ibanAttendu', e.IBAN); await p.click('form[action$="/compte"] button'); await p.waitForLoadState();
    await p.setInputFiles('#fichierReleve', e.WORK + '/releve.xml'); await p.click('form[action$="/importer"] button'); await p.waitForLoadState();
    await p.goto(e.BASE + '/fin-annee/comptes'); await snap('2-avant-classement', false);
    await p.click('#boutonClasser'); await p.waitForLoadState(); await snap('3-file-a-valider');
    // le jumeau « Virement fictif » : choisir 2850 pour le premier -> une règle est proposée
    const ligne = p.locator('#listeAValider tr', { hasText: 'Propriétaire Fictif' }).first();
    await ligne.locator('details summary').click(); await ligne.locator('select').selectOption('2850'); await ligne.locator('details button').click(); await p.waitForLoadState();
    await snap('4-regle-proposee');
    await p.setInputFiles('#fichierPlan', e.WORK + '/plan.csv'); await p.click('form[action$="/plan/apercu"] button'); await p.waitForLoadState(); await p.click('#apercuAppliquer'); await p.waitForLoadState();
    await p.locator('#plan ~ details summary').first().click(); await snap('5-plan-fiduciaire');
    await ctx.close();
  }
  await b.close();
})().catch(x => { console.error(x.message); process.exit(1); });
