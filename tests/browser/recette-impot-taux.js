// BILLING-IMPOT-TAUX — écran « Impôt » et « Vue d'ensemble » à 390 px (téléphone) et 1280 px (bureau) : aucun débordement horizontal, aide visible, gestes annulables.
// Lancé par tests/browser/recette-impot-taux.py (instance JETABLE, données inventées). Jamais la production (8091), jamais le staging (8092). Un seul navigateur à la fois.
// OUT_DIR=… : captures pleine page de chaque écran.
const { chromium } = require('/root/node_modules/playwright');
const path = require('path');
const BASE = process.env.BASE_URL, PW = process.env.RECETTE_PW, OUT = process.env.OUT_DIR || '';
if (!BASE || /:(8091|8092)\b/.test(BASE)) throw new Error('BASE_URL : instance de test jetable seulement (ni 8091 ni 8092)');
const results = []; let section = '';
const check = (name, ok, detail = '') => { results.push({ section, name, ok: !!ok }); console.log((ok ? 'PASS ' : 'FAIL ') + `[${section}] ${name}` + (ok ? '' : ' — ' + String(detail).slice(0, 300))); };
const cliquer = async (page, loc) => { await Promise.all([page.waitForNavigation({ waitUntil: 'load' }), loc.click()]); await page.waitForTimeout(120); };
// débordement : la page ne défile pas en largeur, et aucun élément visible ne dépasse le bord droit (hors zones prévues pour défiler : .tablewrap, menu)
const debordement = page => page.evaluate(() => {
  const w = document.documentElement.clientWidth, out = [];
  if (document.documentElement.scrollWidth > w + 1) out.push(`page ${document.documentElement.scrollWidth} > ${w}`);
  for (const el of document.querySelectorAll('#contenu *, main *')) {
    if (el.closest('.tablewrap, .subnav, pre')) continue;
    const r = el.getBoundingClientRect(); if (r.width && r.right > w + 1) out.push(`${el.tagName.toLowerCase()}${el.id ? '#' + el.id : ''}${el.className && typeof el.className === 'string' ? '.' + el.className.split(' ')[0] : ''} ${Math.round(r.right)}`);
  }
  return out.slice(0, 6);
});
const message = page => page.evaluate(() => { const m = document.querySelector('.msg'); return m ? m.textContent.trim() : ''; });
const capture = async (page, nom) => { if (OUT) await page.screenshot({ path: path.join(OUT, `${section.replace(/\W+/g, '-')}-${nom}.png`), fullPage: true }); };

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

    // 1. Impôt 2026 : barème officiel par défaut, aide en trois façons, estimation proposée
    await page.goto(BASE + '/fin-annee/impot?annee=2026');
    let d = await debordement(page); check('Impôt 2026 : aucun débordement horizontal', d.length === 0, d.join(' | '));
    check('Impôt 2026 : « Où trouver les taux » visible', await page.locator('#comment h3').isVisible());
    check('Impôt 2026 : trois façons listées', (await page.locator('#troisFacons > li').count()) === 3);
    check('Impôt 2026 : mention de la calculette officielle', (await page.locator('#impotMentionBareme').textContent()).includes("l'avis de taxation prévaut"));
    check('Impôt 2026 : impôt total calculé (plus « à calculer »)', !(await page.locator('#impotTotal').textContent()).includes('à calculer'));
    check('Impôt 2026 : barème pas à pas affiché', await page.locator('#tableBareme').isVisible());
    check('Impôt 2026 : estimation d\'après l\'an dernier proposée (15 %)', (await page.locator('#tauxEstime').textContent()).includes('15'));
    await capture(page, '1-impot-2026-bareme');
    // 2. « Utiliser cette estimation » puis « Ne plus utiliser »
    await cliquer(page, page.locator('#btnUtiliserEstimation'));
    check('Utiliser cette estimation : message', (await message(page)).includes("Estimation d'après l'an dernier utilisée"), await message(page));
    check('Utiliser cette estimation : méthode affichée en haut', (await page.locator('#impotMethode').textContent()).includes("estimation d'après l'an dernier"));
    d = await debordement(page); check('Impôt (estimation) : aucun débordement horizontal', d.length === 0, d.join(' | '));
    await capture(page, '2-impot-2026-estimation');
    await cliquer(page, page.locator('#btnAnnulerEstimation'));
    check('Ne plus utiliser l\'estimation : message', (await message(page)).includes("n'est plus utilisée"), await message(page));
    // 3. Saisie par les deux montants de l'avis, puis effacer
    await page.fill('#avisImpotBenefice', '3480'); await page.fill('#avisBeneficeImposable', '40000'); await page.fill('#avisImpotCapital', '480'); await page.fill('#avisCapitalImposable', '120000');
    await cliquer(page, page.locator('#formTaux button').last());
    check('Saisie par montants : taux calculés 8,7 % et 4 ‰', (await message(page)).includes('bénéfice 8,7 % ; capital 4 ‰'), await message(page));
    await capture(page, '3-impot-2026-taux-avis');
    await cliquer(page, page.locator('#btnEffacerTaux'));
    check('Effacer mes taux : retour au barème', (await message(page)).includes("Taux de l'avis effacés"), await message(page));
    // 4. Impôt 2027 : pas de barème pour cette année -> « à calculer », fédéral visible
    await page.goto(BASE + '/fin-annee/impot?annee=2027');
    d = await debordement(page); check('Impôt 2027 : aucun débordement horizontal', d.length === 0, d.join(' | '));
    check('Impôt 2027 : « n\'est pas encore calculé » en haut', await page.locator('#impotACalculer').isVisible());
    await capture(page, '4-impot-2027-a-calculer');
    // 5. Vue d'ensemble 2026 (barème) et 2027 (« à calculer — voir comment » -> écran Impôt, encadré d'aide)
    await page.goto(BASE + '/fin-annee/vue-ensemble?annee=2026');
    d = await debordement(page); check('Vue d\'ensemble 2026 : aucun débordement horizontal', d.length === 0, d.join(' | '));
    check('Vue d\'ensemble 2026 : détail de l\'impôt (3 lignes)', (await page.locator('#ensImpotDetail tr').count()) === 4);
    await capture(page, '5-ensemble-2026');
    await page.goto(BASE + '/fin-annee/vue-ensemble?annee=2027');
    d = await debordement(page); check('Vue d\'ensemble 2027 : aucun débordement horizontal', d.length === 0, d.join(' | '));
    check('Vue d\'ensemble 2027 : impôt fédéral affiché', (await page.locator('#ensImpotDetail').textContent()).includes('Impôt fédéral direct'));
    await capture(page, '6-ensemble-2027');
    await cliquer(page, page.locator('#ensGeneveVoirComment'));
    check('« voir comment » mène à l\'écran Impôt, encadré d\'aide', page.url().includes('/fin-annee/impot?annee=2027#comment'), page.url());
    const vis = await page.evaluate(() => { const r = document.querySelector('#comment').getBoundingClientRect(); return r.top >= -2 && r.top < window.innerHeight; });
    check('« voir comment » : l\'encadré d\'aide est à l\'écran', vis);
    await ctx.close();
  }
  await browser.close();
  section = 'console'; check('aucune erreur JavaScript ni de politique de sécurité (CSP)', errs.length === 0, errs.join(' | '));
  const ko = results.filter(r => !r.ok).length;
  console.log(`\n${results.length - ko}/${results.length} PASS`);
  process.exit(ko ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
