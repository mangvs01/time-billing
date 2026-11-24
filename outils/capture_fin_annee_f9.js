// Pilote Playwright de capture_fin_annee_f9.py (BFA-F9) : « Et si ? » rempli et envoyé par le formulaire (POST : l'adresse ne change pas), trésorerie « après » avec un solde d'impôt estimé, scénario gardé puis recalculé, Vue d'ensemble.
const { chromium } = require('playwright');
const e = process.env;
(async () => {
  const b = await chromium.launch();
  for (const [nom, w, h] of [e.VUE === 'bureau' ? ['bureau-1280', 1280, 900] : ['mobile-390', 390, 844]]) {
    const ctx = await b.newContext({ viewport: { width: w, height: h } }); const p = await ctx.newPage();
    await p.goto(e.BASE + '/login'); await p.fill('input[name=username]', e.USER_NAME); await p.fill('input[name=password]', e.PASS); await p.click('button'); await p.waitForLoadState();
    const snap = async (s) => p.screenshot({ path: `${e.OUT}/${nom}-${s}.png`, fullPage: true });
    await p.goto(e.BASE + '/fin-annee'); await p.fill('#ibanAttendu', e.IBAN); await p.click('form[action$="/compte"] button'); await p.waitForLoadState();
    await p.setInputFiles('#fichierReleve', e.WORK + '/releve.xml'); await p.click('form[action$="/importer"] button'); await p.waitForLoadState();
    await p.goto(e.BASE + '/fin-annee/comptes'); await p.click('#boutonClasser'); await p.waitForLoadState();
    for (const f of [{ taux_benefice: '11.5' }, { taux_capital: '0.5' }, { base: 'apres_impot' }]) await ctx.request.post(e.BASE + '/fin-annee/impot/taux', { form: Object.assign({ annee: '2026' }, f) });
    for (const [n, v] of Object.entries(JSON.parse(e.OUVERTURE))) await ctx.request.post(e.BASE + '/fin-annee/grand-livre/ouverture', { form: { compte: n, montant: v, annee: '2026' } });
    await ctx.request.post(e.BASE + '/fin-annee/grand-livre/cout-horaire', { form: { cout: '90', annee: '2026' } });
    await ctx.request.post(e.BASE + '/fin-annee/grand-livre/echeance', { form: { libelle: 'Assurance RC fictive', compte: '6300', sens: 'debit', montant: '150', premiere: '2026-11-15', periodicite: 'mensuelle', annee: '2026' } });
    await ctx.request.post(e.BASE + '/fin-annee/tresorerie/echeance', { form: { genre: 'solde', date: '2027-01-31', annee: '2026', libelle: 'Solde d\'impôt fictif' } });
    await p.goto(e.BASE + '/fin-annee/vue-ensemble?annee=2026'); await snap('1-vue-ensemble');
    await p.goto(e.BASE + '/fin-annee/et-si?annee=2026'); await snap('2-et-si-vide');
    await p.locator('#fiche-lpp summary').click();
    await p.fill('#lpp_montant', '20000'); await p.fill('#lpp_taux_marginal', '30'); await p.selectOption('#lpp_employeur', 'oui');
    await p.click('#calc-lpp'); await p.waitForLoadState();
    console.log(nom, 'adresse après calcul :', p.url());
    if (p.url().includes('montant') || p.url().includes('taux')) throw new Error('saisie dans l\'adresse : ' + p.url());
    await snap('3-lpp-post');
    await p.fill('#nomScenario', 'Rachat 20 000'); await p.click('#formGarder button'); await p.waitForLoadState();
    await snap('4-scenario-garde');
    await p.locator('#tableScenarios button:has-text("Recalculer")').click(); await p.waitForLoadState();
    console.log(nom, 'adresse après recalcul :', p.url());
    if (p.url().includes('montant')) throw new Error('saisie dans l\'adresse : ' + p.url());
    await snap('5-recalcul-post');
    await ctx.close();
  }
  await b.close();
})().catch(x => { console.error(x.message); process.exit(1); });
