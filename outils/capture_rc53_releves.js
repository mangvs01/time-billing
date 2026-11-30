// Pilote Playwright de capture_rc53_releves.py : VUE (mobile | bureau) × SCENARIO (reel | pdf | associer), base Fin d'année neuve à chaque fois.
const { chromium } = require('playwright');
const e = process.env;
(async () => {
  const b = await chromium.launch();
  const [nom, w, h] = e.VUE === 'bureau' ? ['1280', 1280, 900] : ['390', 390, 844];
  const ctx = await b.newContext({ viewport: { width: w, height: h } }); const p = await ctx.newPage();
  await p.goto(e.BASE + '/login'); await p.fill('input[name=username]', e.USER_NAME); await p.fill('input[name=password]', e.PASS); await p.click('button'); await p.waitForLoadState();
  const snap = async (s) => p.screenshot({ path: `${e.OUT}/${nom}-${s}.png`, fullPage: true });
  const depose = async (fichier) => { await p.setInputFiles('#fichierReleve', e.WORK + '/' + fichier); await p.click('form[action$="/importer"] button'); await p.waitForLoadState(); };
  await p.goto(e.BASE + '/fin-annee');
  await p.fill('#ibanAttendu', e.IBAN); await p.click('form[action$="/compte"] button'); await p.waitForLoadState();
  if (e.SCENARIO === 'reel') {
    await snap('1-ecran-import');
    await depose('export-ubs-novembre.csv'); await snap('2-csv-structure-reelle-importe');
  } else if (e.SCENARIO === 'pdf') {
    await depose('releve-ubs-novembre.pdf'); await snap('3-pdf-importe');
  } else {
    await depose('export-autre-banque.csv'); await snap('4-associer-les-colonnes');
    await p.setInputFiles('#fichierAssocier', e.WORK + '/export-autre-banque.csv'); await p.click('#formAssocier button'); await p.waitForLoadState();
    await snap('5-associe-importe');
    await p.click('#formOublier button'); await p.waitForLoadState(); await snap('6-associations-oubliees');
    await depose('sans-titres.csv'); await snap('7-sans-titres-diagnostic-anonymise');
  }
  await ctx.close(); await b.close();
})().catch(x => { console.error(x.message); process.exit(1); });
