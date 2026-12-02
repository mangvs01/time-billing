// Pilote Playwright de capture_simu_prerempli.py : à 1280 ou 390 px selon VUE (bureau | mobile). Fiche « Salaire ou dividende » sans grand livre, puis préremplie d'après le grand livre 2025
// inventé (détail déplié), résultat du calcul avec les valeurs proposées, taux marginal gardé pour les trois fiches. Les erreurs JavaScript de la page font échouer la capture.
const { chromium } = require('playwright');
const e = process.env;
(async () => {
  const b = await chromium.launch();
  const [nom, w, h] = e.VUE === 'bureau' ? ['bureau-1280', 1280, 900] : ['mobile-390', 390, 844];
  const ctx = await b.newContext({ viewport: { width: w, height: h } }); const p = await ctx.newPage();
  const erreurs = []; p.on('pageerror', x => erreurs.push(x.message));
  await p.goto(e.BASE + '/login'); await p.fill('input[name=username]', e.USER_NAME); await p.fill('input[name=password]', e.PASS); await p.click('button'); await p.waitForLoadState();
  const fiche = async (k, s) => p.locator('#fiche-' + k).screenshot({ path: `${e.OUT}/${nom}-${s}.png` });
  await p.goto(e.BASE + '/fin-annee'); await p.fill('#ibanAttendu', e.IBAN); await p.click('form[action$="/compte"] button'); await p.waitForLoadState();
  await p.setInputFiles('#fichierReleve', e.WORK + '/releve.xml'); await p.click('form[action$="/importer"] button'); await p.waitForLoadState();
  await p.goto(e.BASE + '/fin-annee/comptes'); await p.click('#boutonClasser'); await p.waitForLoadState();
  for (const f of [{ taux_benefice: '11.5' }, { taux_capital: '0.5' }, { base: 'apres_impot' }]) await ctx.request.post(e.BASE + '/fin-annee/impot/taux', { form: Object.assign({ annee: '2026' }, f) });
  for (const [n, v] of Object.entries(JSON.parse(e.OUVERTURE))) await ctx.request.post(e.BASE + '/fin-annee/grand-livre/ouverture', { form: { compte: n, montant: v, annee: '2026' } });
  await ctx.request.post(e.BASE + '/fin-annee/grand-livre/cout-horaire', { form: { cout: '90', annee: '2026' } });
  // 1. sans grand livre de l'an dernier
  await p.goto(e.BASE + '/fin-annee/et-si?annee=2026&fiche=salaire_dividende'); await fiche('salaire_dividende', '1-sans-grand-livre');
  // 2. dépôt du grand livre 2025 inventé, puis fiche préremplie, détail déplié
  await p.goto(e.BASE + '/fin-annee/exercices-precedents'); await p.setInputFiles('#docAnterieur', e.WORK + '/grand-livre-2025-fictif.pdf'); await p.click('#formDeposer button'); await p.waitForLoadState();
  await p.goto(e.BASE + '/fin-annee/et-si?annee=2026&fiche=salaire_dividende');
  await p.click('#detail-salaire_dividende-cot_employeur summary'); await p.click('#detail-salaire_dividende-cot_employe summary'); await fiche('salaire_dividende', '2-preremplie');
  if (e.VUE === 'bureau') await p.screenshot({ path: `${e.OUT}/${nom}-2b-page-entiere.png`, fullPage: true });
  // 3. calcul avec les valeurs proposées, telles quelles
  await p.click('#calc-salaire_dividende'); await p.waitForLoadState(); await fiche('salaire_dividende', '3-resultat');
  // 4. taux marginal gardé pour les trois fiches (depuis la fiche 3e pilier A)
  await p.goto(e.BASE + '/fin-annee/et-si?annee=2026&fiche=pilier3a'); await p.fill('#pilier3a_montant', '6000'); await p.fill('#pilier3a_taux_marginal', '33,5');
  await p.click('#form-pilier3a button[formaction^="/fin-annee/et-si/mon-taux#"]'); await p.waitForLoadState(); await fiche('pilier3a', '4-taux-garde');
  await p.goto(e.BASE + '/fin-annee/et-si?annee=2026&fiche=salaire_dividende'); await fiche('salaire_dividende', '5-taux-garde-repris');
  await ctx.close(); await b.close();
  if (erreurs.length) { console.error('erreurs JavaScript : ' + erreurs.join(' | ')); process.exit(1); }
})().catch(x => { console.error(x.message); process.exit(1); });
