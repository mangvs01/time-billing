// BILL-CATEGORIES-COULEUR — écran « Fin d'année → Catégories ». Lancé par tests/browser/recette-categories-couleur.py (instance JETABLE, données inventées sur 3 ans).
// Jamais la production (8091), jamais le staging (8092). Un seul Chromium : bureau 1280 px sombre, bureau 1280 px clair, téléphone 390 px sombre. OUT_DIR=… : captures.
const { chromium } = require('/root/node_modules/playwright');
const path = require('path');
const BASE = process.env.BASE_URL, PW = process.env.RECETTE_PW, OUT = process.env.OUT_DIR || '';
if (!BASE || /:(8091|8092)\b/.test(BASE)) throw new Error('BASE_URL : instance de test jetable seulement (ni 8091 ni 8092)');
const results = []; let section = '';
const check = (name, ok, detail = '') => { results.push({ section, name, ok: !!ok }); console.log((ok ? 'PASS ' : 'FAIL ') + `[${section}] ${name}` + (ok ? '' : ' — ' + String(detail).slice(0, 400))); };
const debordement = page => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
const aller = async (page, q) => { await page.goto(BASE + '/fin-annee/categories' + q); };
const cliquer = async (page, loc) => { await Promise.all([page.waitForNavigation({ waitUntil: 'load' }), loc.click()]); };
// capture de la section « Catégories » (de son titre à sa fin) ; les éléments fixes (barre d'onglets du téléphone) sont masqués LE TEMPS de la capture
const capture = async (page, nom, sel = '#categories') => { if (!OUT) return;
  const caches = await page.evaluate(() => { let k = 0; for (const n of document.querySelectorAll('body *')) { if (getComputedStyle(n).position === 'fixed') { n.dataset.capCache = '1'; n.style.visibility = 'hidden'; k++; } } return k; });
  await page.locator(sel).screenshot({ path: path.join(OUT, `${section}-${nom}.png`) });
  if (caches) await page.evaluate(() => { for (const n of document.querySelectorAll('[data-cap-cache]')) { n.style.visibility = ''; delete n.dataset.capCache; } }); };
const rgb = h => { const n = parseInt(h.slice(1), 16); return `rgb(${n >> 16}, ${(n >> 8) & 255}, ${n & 255})`; };
const SOMBRE_LOYER = '#e76624', CLAIR_LOYER = '#f47230';          // « Loyer » : 2e catégorie de dépenses de l'historique -> 2e teinte de la palette

(async () => {
  const errs = [];
  const browser = await chromium.launch();
  for (const [label, vp, theme] of [['bureau-1280-sombre', { width: 1280, height: 900 }, 'dark'], ['bureau-1280-clair', { width: 1280, height: 900 }, 'light'], ['telephone-390-sombre', { width: 390, height: 844 }, 'dark']]) {
    section = label;
    const ctx = await browser.newContext({ viewport: vp, locale: 'fr-CH', hasTouch: label.startsWith('telephone') }); const page = await ctx.newPage();
    await ctx.addInitScript(t => { try { localStorage.setItem('tb-theme', t); } catch (e) {} }, theme);
    page.on('pageerror', e => errs.push(`${section} ${e.message}`)); page.on('console', m => { if (m.type() === 'error') errs.push(`${section} ${m.text()}`); });
    await page.goto(BASE + '/login'); await page.fill('input[name=username]', 'admin'); await page.fill('input[name=password]', PW);
    await Promise.all([page.waitForNavigation(), page.click('button')]);

    // 1. entrée par le menu Fin d'année
    await page.goto(BASE + '/fin-annee/grand-livre?annee=2026');
    await cliquer(page, page.locator('#finNav a', { hasText: 'Catégories' }));
    check('menu Fin d\'année → « Catégories » ouvre l\'écran (année en cours)', (await page.locator('#catTitre').innerText()).trim() === '2026');
    check('thème appliqué', (await page.evaluate(() => document.documentElement.getAttribute('data-theme'))) === theme);

    // 2. année 2024 : 7 catégories + « Autres », chaque ligne avec pastille, nom, montant et part écrits
    await aller(page, '?genre=annee&p=2024');
    const lignes = page.locator('#catDepensesTable tr[data-cle]');
    check('2024, dépenses : 7 catégories + « Autres »', await lignes.count() === 8, await lignes.count());
    const txt = await page.locator('#catDepensesTable').innerText();
    check('noms, montants et parts écrits (pas la couleur seule)', /Salaires/.test(txt) && /Autres \(2 catégories\)/.test(txt) && /\d+,\d %/.test(txt) && /CHF/.test(txt), txt);
    const fond = await page.locator('#catDepensesTable tr[data-cle="6000"] .cat-sw').evaluate(n => getComputedStyle(n).backgroundColor);
    check(`pastille « Loyer » dans la teinte ${theme === 'dark' ? 'sombre' : 'claire'} de la palette`, fond === rgb(theme === 'dark' ? SOMBRE_LOYER : CLAIR_LOYER), fond);
    const segs = await page.locator('#catDepenses .cat-compo span').count();
    check('barre de répartition : un segment par ligne', segs === 8, segs);
    check('première période : « Pas de comparaison »', (await page.locator('#catDepenses').innerText()).includes('Pas de comparaison'));
    check('pas de débordement horizontal (année)', await debordement(page) <= 1, await debordement(page));
    await capture(page, '1-annee-2024');

    // 3. mois : avril 2025 (remboursement plus élevé que la dépense, comparaison avec mars)
    await aller(page, '?genre=mois&p=2025-04');
    const dep = await page.locator('#catDepenses').innerText();
    check('avril 2025 : remboursement listé à part', dep.includes('Remboursements plus élevés que les dépenses') && dep.includes('Frais de voyage'), dep);
    check('comparaison avec mars 2025 (flèche et écart écrits)', dep.includes('par rapport à mars 2025') && /[↑↓]/.test(dep), dep);
    const fond2 = await page.locator('#catDepensesTable tr[data-cle="6000"] .cat-sw').evaluate(n => getComputedStyle(n).backgroundColor);
    check('« Loyer » garde la même couleur d\'une période à l\'autre', fond2 === fond, fond2);
    check('pas de débordement horizontal (mois)', await debordement(page) <= 1, await debordement(page));
    await capture(page, '2-mois-avril-2025');

    // 4. clic sur une catégorie : détail des écritures
    await cliquer(page, page.locator('#catDepensesTable a', { hasText: 'Loyer' }));
    const det = await page.locator('#catDetail').innerText();
    check('clic sur « Loyer » : détail avec l\'écriture du mois et « Fermer le détail »', det.includes('Loyer bureau fictif') && det.includes('Fermer le détail') && det.includes('1 écriture'), det);
    check('pas de débordement horizontal (détail)', await debordement(page) <= 1, await debordement(page));
    await capture(page, '3-detail-loyer');

    // 5. navigation : précédent / suivant, semestre, mois creux
    await cliquer(page, page.locator('#catPrec'));
    check('« ← » mène à mars 2025', (await page.locator('#catTitre').innerText()).trim() === 'mars 2025');
    await cliquer(page, page.locator('#catGenres a', { hasText: 'Semestre' }));
    check('bascule « Semestre » : 1er semestre 2025', (await page.locator('#catTitre').innerText()).trim() === '1er semestre 2025');
    await cliquer(page, page.locator('#catSuiv'));
    const s2 = await page.locator('#categories').innerText();
    check('« → » : 2e semestre 2025, la publicité apparaît (« nouveau »)', s2.includes('2e semestre 2025') && s2.includes('Publicité') && s2.includes('nouveau'), s2.slice(0, 600));
    await capture(page, '4-semestre-2025-S2');
    await aller(page, '?genre=mois&p=2025-08');
    const creux = await page.locator('#categories').innerText();
    check('mois creux (août 2025) : « Aucun revenu » et « Aucune dépense », rien de cassé', creux.includes('Aucun revenu en août 2025') && creux.includes('Aucune dépense en août 2025'), creux.slice(0, 400));
    if (label === 'bureau-1280-sombre') await capture(page, '5-mois-creux-aout-2025');
    await ctx.close();
  }
  await browser.close();
  section = 'fin';
  check('aucune erreur JavaScript', errs.length === 0, errs.join(' | '));
  const ko = results.filter(r => !r.ok).length;
  console.log(`${results.length - ko}/${results.length} PASS`);
  process.exit(ko ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
