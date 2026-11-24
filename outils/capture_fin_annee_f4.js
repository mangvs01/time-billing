// Pilote Playwright de capture_fin_annee_f4.py : même parcours à 390 ou 1280 px selon VUE (mobile | bureau).
const { chromium } = require('playwright');
const e = process.env;
(async () => {
  const b = await chromium.launch();
  for (const [nom, w, h] of [e.VUE === 'bureau' ? ['bureau-1280', 1280, 900] : ['mobile-390', 390, 844]]) {
    const ctx = await b.newContext({ viewport: { width: w, height: h } }); const p = await ctx.newPage();
    await p.goto(e.BASE + '/login'); await p.fill('input[name=username]', e.USER_NAME); await p.fill('input[name=password]', e.PASS); await p.click('button'); await p.waitForLoadState();
    const snap = async (s, plein = true) => p.screenshot({ path: `${e.OUT}/${nom}-${s}.png`, fullPage: plein });
    await p.goto(e.BASE + '/fin-annee/grand-livre?annee=2026'); await snap('1-sans-releve');
    await p.goto(e.BASE + '/fin-annee'); await p.fill('#ibanAttendu', e.IBAN); await p.click('form[action$="/compte"] button'); await p.waitForLoadState();
    await p.setInputFiles('#fichierReleve', e.WORK + '/releve.xml'); await p.click('form[action$="/importer"] button'); await p.waitForLoadState();
    await p.goto(e.BASE + '/fin-annee/comptes'); await p.click('#boutonClasser'); await p.waitForLoadState();
    await p.goto(e.BASE + '/fin-annee/grand-livre?annee=2026'); await snap('2-sans-ouverture');
    for (const [c, v] of [['1020', '50000.00'], ['2800', '20000.00'], ['2970', '30000.00']]) {
      await p.selectOption('#ouvCompte', c); await p.fill('#ouvMontant', v); await p.click('form[action$="/ouverture"] button'); await p.waitForLoadState();
    }
    await p.fill('#coutHoraire', '90'); await p.click('form[action$="/cout-horaire"] button'); await p.waitForLoadState();
    await p.locator('details summary', { hasText: 'Ajouter une échéance' }).click();
    await p.fill('#echLibelle', 'Assurance RC'); await p.selectOption('#echCompte', '6300'); await p.fill('#echMontant', '150'); await p.fill('#echPremiere', '2026-11-15');
    await p.click('form[action$="/echeance"] button'); await p.waitForLoadState();
    await p.goto(e.BASE + '/fin-annee/grand-livre?annee=2026'); await snap('3-complet');
    await p.locator('#travaux').scrollIntoViewIfNeeded(); await p.screenshot({ path: `${e.OUT}/${nom}-4-travaux-carnet.png` });
    await p.locator('#livre ~ details summary').first().click(); await snap('5-grand-livre-detail');
    await ctx.close();
  }
  await b.close();
})().catch(x => { console.error(x.message); process.exit(1); });
