// Pilote Playwright de capture_fin_annee_f7.py : même parcours à 390 ou 1280 px selon VUE (mobile | bureau). Écran « Et si ? » : sans relevé, situation, chaque fiche avec son résultat, donnée manquante, refus.
const { chromium } = require('playwright');
const e = process.env;
(async () => {
  const b = await chromium.launch();
  for (const [nom, w, h] of [e.VUE === 'bureau' ? ['bureau-1280', 1280, 900] : ['mobile-390', 390, 844]]) {
    const ctx = await b.newContext({ viewport: { width: w, height: h } }); const p = await ctx.newPage();
    await p.goto(e.BASE + '/login'); await p.fill('input[name=username]', e.USER_NAME); await p.fill('input[name=password]', e.PASS); await p.click('button'); await p.waitForLoadState();
    const snap = async (s) => p.screenshot({ path: `${e.OUT}/${nom}-${s}.png`, fullPage: true });
    await p.goto(e.BASE + '/fin-annee/et-si?annee=2026'); await snap('1-sans-releve');
    await p.goto(e.BASE + '/fin-annee'); await p.fill('#ibanAttendu', e.IBAN); await p.click('form[action$="/compte"] button'); await p.waitForLoadState();
    await p.setInputFiles('#fichierReleve', e.WORK + '/releve.xml'); await p.click('form[action$="/importer"] button'); await p.waitForLoadState();
    await p.goto(e.BASE + '/fin-annee/comptes'); await p.click('#boutonClasser'); await p.waitForLoadState();
    await p.goto(e.BASE + '/fin-annee/grand-livre?annee=2026');
    await p.locator('details:has(#echLibelle) summary').click(); await p.fill('#echLibelle', 'Assurance RC fictive'); await p.selectOption('#echCompte', '6300'); await p.fill('#echMontant', '150'); await p.fill('#echPremiere', '2026-11-15');
    await p.click('form[action$="/echeance"]:has(#echLibelle) button'); await p.waitForLoadState();
    await p.goto(e.BASE + '/fin-annee/et-si?annee=2026'); await snap('2-situation-donnees-manquantes');
    await p.goto(e.BASE + '/fin-annee/et-si?annee=2026&calculer=1&fiche=lpp&montant=20000&employeur=oui'); await snap('2b-lpp-impot-a-calculer');
    for (const f of [{ taux_benefice: '11.5' }, { taux_capital: '0.5' }, { base: 'apres_impot' }]) await ctx.request.post(e.BASE + '/fin-annee/impot/taux', { form: Object.assign({ annee: '2026' }, f) });
    for (const [n, v] of Object.entries(JSON.parse(e.OUVERTURE))) await ctx.request.post(e.BASE + '/fin-annee/grand-livre/ouverture', { form: { compte: n, montant: v, annee: '2026' } });
    await ctx.request.post(e.BASE + '/fin-annee/grand-livre/cout-horaire', { form: { cout: '90', annee: '2026' } });
    const q = '/fin-annee/et-si?annee=2026&calculer=1&';
    await p.goto(e.BASE + q + 'fiche=lpp&montant=20000&lacune=50000&taux_marginal=30&employeur=oui'); await snap('3-lpp');
    await p.goto(e.BASE + q + 'fiche=lpp&montant=abc&taux_marginal=300'); await snap('4-refus');
    await p.goto(e.BASE + q + 'fiche=pilier3a&montant=8000&affilie=oui&taux_marginal=30'); await snap('5-3a');
    await p.goto(e.BASE + q + 'fiche=salaire_dividende&montant=10000&cot_employeur=15&cot_employe=6&taux_marginal=30&quote_part=70'); await snap('6-salaire-dividende');
    await p.goto(e.BASE + q + 'fiche=achat&prix=3000&mise_en_service=2026-12-01&categorie=amortissement.informatique'); await snap('7-achat');
    await p.goto(e.BASE + q + 'fiche=report_facture&encaissement=2026-12-30%7C281667%7Ccarnet&nouvelle_date=2027-03-15'); await snap('8-report');
    await ctx.close();
  }
  await b.close();
})().catch(x => { console.error(x.message); process.exit(1); });
