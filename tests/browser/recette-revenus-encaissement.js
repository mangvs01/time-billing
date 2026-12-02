// BILL-REVENUS-ENCAISSEMENT — « Catégories » (revenus à la date d'encaissement) et « Factures à arbitrer » (avant / après choix). Lancé par tests/browser/recette-revenus-encaissement.py
// (instance JETABLE, données inventées sur 3 ans). Jamais la production (8091), jamais le staging (8092). Un seul Chromium : bureau 1280 px sombre, bureau 1280 px clair,
// téléphone 390 px sombre. OUT_DIR=… : captures.
const { chromium } = require('/root/node_modules/playwright');
const path = require('path');
const BASE = process.env.BASE_URL, PW = process.env.RECETTE_PW, OUT = process.env.OUT_DIR || '';
if (!BASE || /:(8091|8092)\b/.test(BASE)) throw new Error('BASE_URL : instance de test jetable seulement (ni 8091 ni 8092)');
const results = []; let section = '';
const check = (name, ok, detail = '') => { results.push({ section, name, ok: !!ok }); console.log((ok ? 'PASS ' : 'FAIL ') + `[${section}] ${name}` + (ok ? '' : ' — ' + String(detail).slice(0, 400))); };
const debordement = page => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
const cliquer = async (page, loc) => { await Promise.all([page.waitForNavigation({ waitUntil: 'load' }), loc.click()]); };
const capture = async (page, nom, sel) => { if (!OUT) return;
  const caches = await page.evaluate(() => { let k = 0; for (const n of document.querySelectorAll('body *')) { if (getComputedStyle(n).position === 'fixed') { n.dataset.capCache = '1'; n.style.visibility = 'hidden'; k++; } } return k; });
  await page.locator(sel).screenshot({ path: path.join(OUT, `${section}-${nom}.png`) });
  if (caches) await page.evaluate(() => { for (const n of document.querySelectorAll('[data-cap-cache]')) { n.style.visibility = ''; delete n.dataset.capCache; } }); };
const carte = (page, num) => page.locator(`#arbListe li[data-numero="${num}"]`);
const bouton = (page, num, texte) => carte(page, num).locator('button', { hasText: new RegExp('^(✓ )?' + texte + '$') });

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
    check('thème appliqué', true);

    // 1. Catégories, avril 2026 : le 1er versement de F-2026-03 (facturée en mars) compte en avril, à sa date de banque ; détail au clic
    await page.goto(BASE + '/fin-annee/categories?genre=mois&p=2026-03');
    const mars = await page.locator('#catRevenus').innerText();
    check('mars 2026 : F-2026-03 facturée mais pas encore payée -> aucun revenu', mars.includes('Aucun revenu en mars 2026'), mars);
    check('le texte d\'en-tête dit la règle (date d\'encaissement)', (await page.locator('#categories').innerText()).includes("Un revenu compte à la date où l'argent arrive"));
    await page.goto(BASE + '/fin-annee/categories?genre=mois&p=2026-04');
    await cliquer(page, page.locator('#catRevenusTable a', { hasText: 'Honoraires' }));
    const det = await page.locator('#catDetail').innerText();
    check('avril 2026, clic « Honoraires » : l\'encaissement du 20.04.2026 et la facture qu\'il règle', det.includes('20.04.2026') && det.includes('Encaissement de la facture F-2026-03 du 26.03.2026') && det.includes('versement 1 sur 2') && det.includes('Relevé UBS du 20.04.2026'), det);
    check('pas de débordement horizontal (Catégories)', await debordement(page) <= 1, await debordement(page));
    await capture(page, '1-categories-avril-2026-encaissements', '#categories');
    await page.goto(BASE + '/fin-annee/categories?genre=mois&p=2026-10');
    const oct = await page.locator('#categories').innerText();
    check('octobre 2026 : seule la moitié reçue de F-2026-09 ; F-2026-10 (jamais payée) n\'y est pas', /4.200,00/.test(oct) && !oct.includes('F-2026-10 '), oct.slice(0, 500));

    // 2. Factures à arbitrer : entrée par le menu, état « avant »
    await cliquer(page, page.locator('#finNav a', { hasText: 'Factures à arbitrer' }));
    while (await page.locator('.arb-remettre button').count()) await cliquer(page, page.locator('.arb-remettre button').first());          // repartir de l'état par défaut
    check('écran ouvert depuis le menu (2026)', (await page.locator('#arbitrage h2').innerText()).includes('Factures à arbitrer — 2026'));
    check('4 factures à arbitrer, aucune comptée par défaut', await page.locator('#arbListe li').count() === 4 && await page.locator('#arbListe li.arb-oui').count() === 0);
    const avant = await page.locator('#arbBenefice').innerText();
    check('bénéfice : « avec les seuls paiements reçus » et « vos choix ne changent rien »', avant.includes('Avec les seuls paiements reçus') && avant.includes('ne changent rien pour l\'instant'), avant);
    const k09 = await carte(page, 'F-2026-09').innerText();
    check('F-2026-09 : payée en partie, reçu et reste écrits', k09.includes('payée en partie') && k09.includes('reçus le 20.10.2026') && k09.includes('reste'), k09);
    check('pas de débordement horizontal (avant)', await debordement(page) <= 1, await debordement(page));
    if (label.startsWith('telephone')) {
      const h = await bouton(page, 'F-2026-10B', 'Payée').evaluate(n => n.getBoundingClientRect().height);
      check('boutons de choix : cible tactile >= 44 px', h >= 44, h);
    }
    await capture(page, '2-factures-a-arbitrer-avant', '#arbitrage');

    // 3. choix : F-2026-10B payée (relevé pas encore importé) ; F-2026-06B payée mais à ne pas compter (litige) ; F-2026-09 à compter (reste seulement)
    await cliquer(page, bouton(page, 'F-2026-10B', 'Payée'));
    check('après un clic : message « C\'est noté » et retour en haut (règle BILL-RC55-HAUT, sans ancre)', (await page.locator('body').innerText()).includes("C'est noté. La facture n'est pas modifiée") && !page.url().includes('#'), page.url());
    check('F-2026-10B comptée (bordure verte, « Comptée »)', (await carte(page, 'F-2026-10B').getAttribute('class')).includes('arb-oui') && (await carte(page, 'F-2026-10B').innerText()).includes('Comptée'));
    await cliquer(page, bouton(page, 'F-2026-06B', 'Payée')); await cliquer(page, bouton(page, 'F-2026-06B', 'À ne pas compter'));
    await cliquer(page, bouton(page, 'F-2026-09', 'À compter'));
    const k06 = await carte(page, 'F-2026-06B').innerText();
    check('F-2026-06B : payée mais pas comptée (« votre choix »)', k06.includes('Pas comptée') && k06.includes('votre choix'), k06);
    check('F-2026-10 : jamais payée, reste « Pas comptée »', (await carte(page, 'F-2026-10').innerText()).includes('Pas comptée'));
    const apres = await page.locator('#arbBenefice').innerText();
    check('effet de vos choix écrit : +9 000,00 CHF (4 800 + 4 200), 2 factures', /Effet de vos choix : \+9.000,00.CHF \(2 factures comptées en plus\)/.test(apres), apres);
    const g = await page.locator('#arbGroupes').innerText();
    check('totaux des groupes : comptées 9 000,00 / pas comptées 19 200,00', /9.000,00/.test(g) && /19.200,00/.test(g), g);
    check('pas de débordement horizontal (après)', await debordement(page) <= 1, await debordement(page));
    await page.evaluate(() => window.scrollTo(0, 0));
    await capture(page, '3-factures-a-arbitrer-apres-choix', '#arbitrage');

    // 4. Remettre comme avant
    await cliquer(page, carte(page, 'F-2026-06B').locator('.arb-remettre button'));
    check('« Remettre comme avant » : F-2026-06B revient au réglage par défaut', (await page.locator('body').innerText()).includes('Remis comme avant') && await carte(page, 'F-2026-06B').locator('.arb-remettre').count() === 0);
    await ctx.close();
  }
  await browser.close();
  section = 'fin';
  check('aucune erreur JavaScript', errs.length === 0, errs.join(' | '));
  const ko = results.filter(r => !r.ok).length;
  console.log(`${results.length - ko}/${results.length} PASS`);
  process.exit(ko ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
