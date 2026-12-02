// BILL-RAPPROCHER-HISTORIQUE — factures historiques proposées dans « Paiements et factures » ; alerte « semble déjà payée » explicite + « Ce n'est pas elle » ;
// premier relevé « c'est normal » ; seuil de TVA « volontaire ». Lancé par tests/browser/recette-rapprocher-historique.py (instance JETABLE, données inventées).
// Jamais la production (8091), jamais le staging (8092). Un seul Chromium : bureau (1280 px) puis téléphone (390 px). OUT_DIR=… : captures.
const { chromium } = require('/root/node_modules/playwright');
const path = require('path');
const BASE = process.env.BASE_URL, PW = process.env.RECETTE_PW, OUT = process.env.OUT_DIR || '';
const P1 = process.env.P1_ID, P2 = process.env.P2_ID, PN = process.env.PN_ID;
if (!BASE || /:(8091|8092)\b/.test(BASE)) throw new Error('BASE_URL : instance de test jetable seulement (ni 8091 ni 8092)');
const results = []; let section = '';
const check = (name, ok, detail = '') => { results.push({ section, name, ok: !!ok }); console.log((ok ? 'PASS ' : 'FAIL ') + `[${section}] ${name}` + (ok ? '' : ' — ' + String(detail).slice(0, 400))); };
const texte = page => page.evaluate(() => document.body.innerText.replace(/\s+/g, ' '));
const capture = async (page, nom, sel) => { if (!OUT) return;
  const f = path.join(OUT, `${section}-${nom}.png`);
  if (sel) { const el = page.locator(sel).first(); await el.scrollIntoViewIfNeeded(); await el.screenshot({ path: f }); } else await page.screenshot({ path: f, fullPage: true }); };
const debordement = page => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
const soumettre = async (page, sel) => { await Promise.all([page.waitForNavigation({ waitUntil: 'load' }), page.locator(sel).first().click()]); };
const GL = '/fin-annee/grand-livre?annee=2026';

(async () => {
  const errs = [];
  const browser = await chromium.launch();
  for (const [label, vp] of [['bureau-1280', { width: 1280, height: 900 }], ['telephone-390', { width: 390, height: 844 }]]) {
    section = label;
    const ctx = await browser.newContext({ viewport: vp, locale: 'fr-CH', hasTouch: label.startsWith('telephone') }); const page = await ctx.newPage();
    page.on('pageerror', e => errs.push(`${section} ${e.message}`)); page.on('console', m => { if (m.type() === 'error') errs.push(`${section} ${m.text()}`); });
    page.on('dialog', d => d.accept());
    await page.goto(BASE + '/login'); await page.fill('input[name=username]', 'admin'); await page.fill('input[name=password]', PW);
    await Promise.all([page.waitForNavigation(), page.click('button')]);

    if (label.startsWith('bureau')) {
      // 1. Grand livre : les quatre « À regarder » du propriétaire, tels qu'ils s'affichent maintenant
      await page.goto(BASE + GL);
      let t = await page.locator('#listeControles').innerText();
      check('premier relevé : bouton « C\'est normal : pas de mouvements avant cette date »', t.includes("C'est normal : pas de mouvements avant cette date"), t);
      check('historiques : « 3 paiements reçus … correspondent chacun, au centime, à une facture historique »', /3 paiements reçus \(.*\) correspondent chacun, au centime, à une facture historique/.test(t), t);
      check('déjà payée explicite : facture, mandat, date, montant, paiement, payeur', t.includes("La facture 2026-02 (mandat « Mandat Beta ») du 04.05.2026") && t.includes("reçu le 20.05.2026 de « Beta Imaginaire Sàrl »"), t);
      check('déjà payée : boutons « Rapprocher » et « Ce n\'est pas elle »', t.includes('Rapprocher : ce paiement règle cette facture') && t.includes("Ce n'est pas elle : la compter à encaisser"), t);
      check('seuil TVA : bouton « C\'est volontaire : ne pas dépasser le seuil »', t.includes("C'est volontaire : ne pas dépasser le seuil"), t);
      check('la facture 2026-01 (même montant et même date que l\'historique) n\'est plus « déjà payée »', !t.includes('La facture 2026-01'), t);
      check('pas de débordement horizontal (grand livre, avant)', await debordement(page) <= 1, await debordement(page));
      await capture(page, '1-grand-livre-controles-avant', '#listeControles');

      // 2. Paiements et factures : les factures historiques proposées, la plus proche d'abord
      await page.goto(BASE + '/fin-annee/paiements');
      t = await texte(page);
      check('bandeau : « 3 paiements correspondent chacun à une facture historique de même montant »', t.includes('3 paiements correspondent chacun à une facture historique de même montant'), t.slice(0, 600));
      const b1 = await page.locator(`#hist${P1}`).innerText();
      check('P1 : facture historique du 16.03.2026, mandat Mandat Alpha Printemps', b1.includes('Facture historique du 16.03.2026, mandat Mandat Alpha Printemps'), b1);
      check('P1 : la facture numérotée de même montant passe après', b1.includes('passe après'), b1);
      const b2 = await page.locator(`#hist${P2}`).innerText();
      check('P2 : deux candidates, la plus proche en date (10.04) avant 10.02', b2.indexOf('10.04.2026') > -1 && b2.indexOf('10.04.2026') < b2.indexOf('10.02.2026'), b2);
      await capture(page, '2-paiements-propositions-historiques', `#hist${P1}`);
      await capture(page, '3-paiements-deux-candidates', `#hist${P2}`);
      await soumettre(page, `#hist${P1} form button`);
      t = await texte(page);
      check('confirmer : message « Rapprochement confirmé avec la facture historique »', t.includes('Rapprochement confirmé avec la facture historique'), t.slice(0, 400));
      check('confirmer : la page revient en haut', (await page.evaluate(() => window.scrollY)) < 50);
      check('rapprochements enregistrés : « Historique du 16.03.2026 »', (await page.locator('#listeLiens').innerText()).includes('Historique du 16.03.2026'));
      check('pas de débordement horizontal (paiements)', await debordement(page) <= 1, await debordement(page));
      await capture(page, '4-paiements-rapprochement-enregistre', '#listeLiens');

      // 3. Grand livre : les gestes, mémorisés et annulables
      await page.goto(BASE + GL);
      await soumettre(page, 'form[action="/fin-annee/grand-livre/avis"] button:has-text("C\'est normal")');
      t = await page.locator('#listeControles').innerText();
      check('premier relevé : ligne OK avec la date', t.includes("Premier relevé le 09.01.2026 : vous avez indiqué qu'il n'y a pas eu de mouvements avant cette date"), t);
      await soumettre(page, 'form[action="/fin-annee/grand-livre/pas-ce-paiement"] button');
      t = await page.locator('#listeControles').innerText();
      check('« Ce n\'est pas elle » : la facture 2026-02 est comptée à encaisser (ligne OK annulable)', t.includes('La facture 2026-02 est comptée à encaisser') && !t.includes('semble déjà payée'), t);
      await soumettre(page, 'form[action="/fin-annee/grand-livre/avis"] button:has-text("volontaire")');
      t = await page.locator('#listeControles').innerText();
      check('seuil TVA : ligne d\'information « Chiffre d\'affaires projeté … sur seuil … : marge … CHF »', /Info Chiffre d'affaires projeté .* CHF sur seuil .* CHF : marge .* CHF/.test(t), t);
      check('2 historiques encore à confirmer (P1 confirmé)', /2 paiements reçus \(.*\) correspondent chacun/.test(t), t);
      await capture(page, '5-grand-livre-controles-apres', '#listeControles');
    } else {
      // téléphone : mêmes écrans, état laissé par le bureau ; puis on annule les trois constats et on vérifie le retour des alertes
      await page.goto(BASE + '/fin-annee/paiements');
      check('pas de débordement horizontal (paiements, 390)', await debordement(page) <= 1, await debordement(page));
      await capture(page, '1-paiements-deux-candidates', `#hist${P2}`);
      await page.goto(BASE + GL);
      check('pas de débordement horizontal (grand livre, 390)', await debordement(page) <= 1, await debordement(page));
      await capture(page, '2-grand-livre-controles', '#listeControles');
      for (const sel of ['form[action="/fin-annee/grand-livre/avis/retirer"] button', 'form[action="/fin-annee/grand-livre/avis/retirer"] button', 'form[action="/fin-annee/grand-livre/pas-ce-paiement/annuler"] button']) await soumettre(page, sel);
      const t = await page.locator('#listeControles').innerText();
      check('après « Annuler » : les trois alertes d\'origine reviennent', t.includes("C'est normal : pas de mouvements avant cette date") && t.includes("Ce n'est pas elle : la compter à encaisser") && t.includes("C'est volontaire : ne pas dépasser le seuil"), t);
      await capture(page, '3-grand-livre-apres-annuler', '#listeControles');
    }
    await ctx.close();
  }
  await browser.close();
  check('aucune erreur JavaScript', errs.length === 0, errs.join(' | '));
  const ko = results.filter(r => !r.ok).length;
  console.log(`${results.length - ko}/${results.length} PASS`);
  process.exit(ko ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
