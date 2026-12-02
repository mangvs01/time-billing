// BILL-ALERTES-QUITTANCER — « Vu, ne plus afficher » sur les alertes « À regarder » du grand livre ; « Alertes quittancées (N) » repliée, avec la date et « Réafficher ».
// Lancé par tests/browser/recette-alertes-quittancer.py (instance JETABLE, données inventées). Jamais la production (8091), jamais le staging (8092).
// Un seul Chromium : bureau (1280 px) puis téléphone (390 px). OUT_DIR=… : captures.
const { chromium } = require('/root/node_modules/playwright');
const path = require('path');
const BASE = process.env.BASE_URL, PW = process.env.RECETTE_PW, OUT = process.env.OUT_DIR || '';
if (!BASE || /:(8091|8092)\b/.test(BASE)) throw new Error('BASE_URL : instance de test jetable seulement (ni 8091 ni 8092)');
const results = []; let section = '';
const check = (name, ok, detail = '') => { results.push({ section, name, ok: !!ok }); console.log((ok ? 'PASS ' : 'FAIL ') + `[${section}] ${name}` + (ok ? '' : ' — ' + String(detail).slice(0, 400))); };
const debordement = page => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
const soumettre = async (page, sel) => { await Promise.all([page.waitForNavigation({ waitUntil: 'load' }), page.locator(sel).first().click()]); };
// capture de la zone « 1. Contrôles » : du titre jusqu'à la fin de la liste (ou de la ligne repliée « Alertes quittancées »), y compris le message affiché en haut
const capture = async (page, nom, avecMessage) => { if (!OUT) return;
  const f = path.join(OUT, `${section}-${nom}.png`);
  const zone = await page.evaluate((avecMessage) => {
    const debut = (avecMessage && document.querySelector('.msg')) || document.getElementById('controles');
    const fin = document.getElementById('alertesVues') || document.getElementById('listeControles');
    const a = debut.getBoundingClientRect(), b = fin.getBoundingClientRect(), y = Math.min(a.top, document.getElementById('controles').getBoundingClientRect().top) + window.scrollY;
    return { x: 0, y: Math.max(0, y - 8), width: document.documentElement.clientWidth, height: b.bottom + window.scrollY - y + 16 };
  }, avecMessage);
  // la barre d'onglets fixe du téléphone se superposerait à la capture : masquée LE TEMPS de la capture seulement (la page elle-même n'est pas modifiée)
  const caches = await page.evaluate(() => { let k = 0; for (const n of document.querySelectorAll('body *')) { if (getComputedStyle(n).position === 'fixed') { n.dataset.capCache = '1'; n.style.visibility = 'hidden'; k++; } } return k; });
  await page.screenshot({ path: f, fullPage: true, clip: zone });
  if (caches) await page.evaluate(() => { for (const n of document.querySelectorAll('[data-cap-cache]')) { n.style.visibility = ''; delete n.dataset.capCache; } }); };
const GL = '/fin-annee/grand-livre?annee=2026';
const VU = 'form[action="/fin-annee/grand-livre/vu"] button';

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

    // 1. avant : chaque alerte sans bouton propre a « Vu, ne plus afficher » ; celles qui ont leur bouton le gardent
    await page.goto(BASE + GL);
    let t = await page.locator('#listeControles').innerText();
    const n = await page.locator(VU).count();
    check('« Vu, ne plus afficher » sur 7 alertes (bilan, compte UBS, non classés, TVA, paiements, historiques, factures anciennes)', n === 7, n);
    check('le premier relevé garde « C\'est normal », « semble déjà payée » garde ses deux boutons', t.includes("C'est normal : pas de mouvements avant cette date") && t.includes("Ce n'est pas elle : la compter à encaisser"), t);
    check('pas de ligne « Alertes quittancées » tant que rien n\'est vu', await page.locator('#alertesVues').count() === 0);
    check('pas de débordement horizontal (avant)', await debordement(page) <= 1, await debordement(page));
    await capture(page, '1-a-regarder-avec-boutons', false);

    // 2. clic sur « Vu, ne plus afficher » de l'alerte « Compte UBS du grand livre ≠ solde du dernier relevé », puis celle des paiements pas rapprochés
    await soumettre(page, `li.fa-ctl-banque ${VU}`);
    await soumettre(page, `li.fa-ctl-paiements_non_rapproches ${VU}`);
    t = await page.locator('#listeControles').innerText();
    const corps = await page.evaluate(() => document.body.innerText.replace(/\s+/g, ' '));
    check('message « C\'est noté : cette alerte n\'est plus affichée pour l\'exercice 2026 »', corps.includes("C'est noté : cette alerte n'est plus affichée pour l'exercice 2026"), corps.slice(0, 500));
    check('les deux alertes ont quitté la liste « À regarder »', !t.includes('Compte UBS du grand livre') && !t.includes("pas encore rapprochés d'une facture"), t);
    check('les autres restent (5 boutons « Vu »)', await page.locator(VU).count() === 5);
    const resume = await page.locator('#alertesVues summary').innerText();
    check('ligne repliée « Alertes quittancées (2) »', resume.trim() === 'Alertes quittancées (2)', resume);
    check('repliée par défaut', !(await page.locator('#alertesVues').evaluate(d => d.open)));
    check('pas de débordement horizontal (après)', await debordement(page) <= 1, await debordement(page));
    await capture(page, '2-apres-un-clic', true);

    // 3. dépliée : les alertes vues, avec la date, et « Réafficher »
    await page.locator('#alertesVues summary').click();
    const bloc = await page.locator('#alertesVues').innerText();
    check('dépliée : le texte de l\'alerte, « Vue le JJ.MM.AAAA » et « Réafficher »', bloc.includes('Compte UBS du grand livre') && /Vue le \d\d\.\d\d\.\d{4}/.test(bloc) && bloc.includes('Réafficher'), bloc);
    check('pas de débordement horizontal (dépliée)', await debordement(page) <= 1, await debordement(page));
    await capture(page, '3-alertes-quittancees-depliee', false);

    // 4. « Réafficher » : les deux reviennent (état propre pour l'écran suivant)
    await soumettre(page, 'li.fa-vue-banque form button');
    check('après un « Réafficher » : « Alertes quittancées (1) »', (await page.locator('#alertesVues summary').innerText()).trim() === 'Alertes quittancées (1)');
    await page.locator('#alertesVues summary').click();          // la page rechargée la remontre repliée
    await soumettre(page, 'li.fa-vue-paiements_non_rapproches form button');
    t = await page.locator('#listeControles').innerText();
    check('après « Réafficher » : les alertes sont de retour, plus de ligne repliée', t.includes('Compte UBS du grand livre') && await page.locator('#alertesVues').count() === 0 && await page.locator(VU).count() === 7, t);
    await ctx.close();
  }
  await browser.close();
  section = 'fin';
  check('aucune erreur JavaScript', errs.length === 0, errs.join(' | '));
  const ko = results.filter(r => !r.ok).length;
  console.log(`${results.length - ko}/${results.length} PASS`);
  process.exit(ko ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
