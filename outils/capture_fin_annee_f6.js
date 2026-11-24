// Pilote Playwright de capture_fin_annee_f6.py : même parcours à 390 ou 1280 px selon VUE (mobile | bureau). Écran « Trésorerie » : sans relevé, avec relevé, point bas sous zéro, échéances, calendrier.
const { chromium } = require('playwright');
const e = process.env;
(async () => {
  const b = await chromium.launch();
  for (const [nom, w, h] of [e.VUE === 'bureau' ? ['bureau-1280', 1280, 900] : ['mobile-390', 390, 844]]) {
    const ctx = await b.newContext({ viewport: { width: w, height: h } }); const p = await ctx.newPage();
    await p.goto(e.BASE + '/login'); await p.fill('input[name=username]', e.USER_NAME); await p.fill('input[name=password]', e.PASS); await p.click('button'); await p.waitForLoadState();
    const snap = async (s, plein = true) => p.screenshot({ path: `${e.OUT}/${nom}-${s}.png`, fullPage: plein });
    await p.goto(e.BASE + '/fin-annee/tresorerie'); await snap('1-sans-releve');
    await p.goto(e.BASE + '/fin-annee'); await p.fill('#ibanAttendu', e.IBAN); await p.click('form[action$="/compte"] button'); await p.waitForLoadState();
    await p.setInputFiles('#fichierReleve', e.WORK + '/releve.xml'); await p.click('form[action$="/importer"] button'); await p.waitForLoadState();
    await p.goto(e.BASE + '/fin-annee/comptes'); await p.click('#boutonClasser'); await p.waitForLoadState();
    await p.goto(e.BASE + '/fin-annee/grand-livre?annee=2026');
    await p.locator('details:has(#echLibelle) summary').click(); await p.fill('#echLibelle', 'Assurance RC fictive'); await p.selectOption('#echCompte', '6300'); await p.fill('#echMontant', '150'); await p.fill('#echPremiere', '2026-11-15');
    await p.click('form[action$="/echeance"]:has(#echLibelle) button'); await p.waitForLoadState();
    await p.goto(e.BASE + '/fin-annee/tresorerie'); await snap('2-prevision');
    const ouvrir = () => p.evaluate(() => { document.querySelector('details:has(#ecGenre)').open = true; });
    await ouvrir(); await p.fill('#ecDate', '2026-12-15'); await p.fill('#ecMontant', '3200'); await p.fill('#ecLibelle', 'Acompte fictif n° 1'); await p.click('#formEcheance button'); await p.waitForLoadState();
    await ouvrir(); await p.selectOption('#ecGenre', 'declaration'); await p.fill('#ecDate', '2027-06-30'); await p.fill('#ecMontant', ''); await p.click('#formEcheance button'); await p.waitForLoadState();
    await snap('3-avec-echeances');
    await p.locator('#echeances').scrollIntoViewIfNeeded(); await p.screenshot({ path: `${e.OUT}/${nom}-4-echeances.png` });
    await ouvrir(); await p.selectOption('#ecGenre', 'acompte'); await p.fill('#ecDate', '2026-11-20'); await p.fill('#ecMontant', '60000'); await p.fill('#ecLibelle', 'Acompte très élevé fictif'); await p.click('#formEcheance button'); await p.waitForLoadState();
    await snap('5-point-bas-negatif');
    await p.goto(e.BASE + '/calendrier?mois=2026-12'); await snap('6-calendrier-decembre');
    await ctx.close();
  }
  await b.close();
})().catch(x => { console.error(x.message); process.exit(1); });
