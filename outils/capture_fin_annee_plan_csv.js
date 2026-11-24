// Pilote Playwright de capture_fin_annee_plan_csv.py : parcours « plan de la fiduciaire » à 390 ou 1280 px selon VUE (mobile | bureau) : aperçu d'un export Abacus, application, refus d'un relevé bancaire.
const { chromium } = require('playwright');
const e = process.env;
(async () => {
  const b = await chromium.launch();
  for (const [nom, w, h] of [e.VUE === 'bureau' ? ['bureau-1280', 1280, 900] : ['mobile-390', 390, 844]]) {
    const ctx = await b.newContext({ viewport: { width: w, height: h } }); const p = await ctx.newPage();
    await p.goto(e.BASE + '/login'); await p.fill('input[name=username]', e.USER_NAME); await p.fill('input[name=password]', e.PASS); await p.click('button'); await p.waitForLoadState();
    const snap = async (s) => p.screenshot({ path: `${e.OUT}/${nom}-${s}.png`, fullPage: true });
    await p.goto(e.BASE + '/fin-annee/comptes'); await p.locator('#fichierPlan').scrollIntoViewIfNeeded(); await snap('1-choix-du-fichier');
    await p.setInputFiles('#fichierPlan', e.WORK + '/abacus.csv'); await p.click('form[action$="/plan/apercu"] button'); await p.waitForLoadState(); await snap('2-apercu-abacus');
    await p.click('#apercuAppliquer'); await p.waitForLoadState(); await p.locator('#plan ~ details summary').first().click(); await snap('3-apres-application');
    await p.setInputFiles('#fichierPlan', e.WORK + '/releve.csv'); await p.click('form[action$="/plan/apercu"] button'); await p.waitForLoadState(); await snap('4-refus-format-inconnu');
    await p.goto(e.BASE + '/fin-annee/comptes'); await p.setInputFiles('#fichierPlan', e.WORK + '/numeros.csv'); await p.click('form[action$="/plan/apercu"] button'); await p.waitForLoadState(); await snap('5-apercu-numeros-reecrits');
    await ctx.close();
  }
  await b.close();
})().catch(x => { console.error(x.message); process.exit(1); });
