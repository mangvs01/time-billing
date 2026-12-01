// BILL-RC56-VENTILER — redéposer les relevés CSV déjà importés découpe les ordres groupés restés entiers, chaque facture reçoit son compte ; « Ventiler » à la main
// garde les lignes tapées quand la somme ne tombe pas juste. Lancé par tests/browser/recette-rc56-ventiler.py (instance JETABLE, données inventées).
// Jamais la production (8091), jamais le staging (8092). Chromium, bureau (1280 px) puis téléphone (390 px). OUT_DIR=… : captures.
const { chromium } = require('/root/node_modules/playwright');
const path = require('path');
const BASE = process.env.BASE_URL, PW = process.env.RECETTE_PW, OUT = process.env.OUT_DIR || '';
const FICHIERS = (process.env.FICHIERS || '').split('|').filter(Boolean), ORDRE = process.env.ORDRE_ID, SALAIRES = process.env.SALAIRES_ID;
if (!BASE || /:(8091|8092)\b/.test(BASE)) throw new Error('BASE_URL : instance de test jetable seulement (ni 8091 ni 8092)');
const results = []; let section = '';
const check = (name, ok, detail = '') => { results.push({ section, name, ok: !!ok }); console.log((ok ? 'PASS ' : 'FAIL ') + `[${section}] ${name}` + (ok ? '' : ' — ' + String(detail).slice(0, 300))); };
const texte = page => page.evaluate(() => document.body.innerText.replace(/\s+/g, ' '));
const capture = async (page, nom, sel) => { if (!OUT) return;
  const f = path.join(OUT, `rc56-${section.replace(/\W+/g, '-')}-${nom}.png`);
  if (sel) { const el = page.locator(sel).first(); await el.scrollIntoViewIfNeeded(); await el.screenshot({ path: f }); } else await page.screenshot({ path: f, fullPage: true }); };
const visible = (page, sel) => page.evaluate(s => { const e = document.querySelector(s); if (!e) return false; const r = e.getBoundingClientRect(); return r.height > 0 && r.width > 0; }, sel);
const debordement = page => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);

(async () => {
  const errs = [];
  const browser = await chromium.launch();
  for (const [label, vp] of [['bureau', { width: 1280, height: 800 }], ['telephone', { width: 390, height: 844 }]]) {
    section = label;
    const ctx = await browser.newContext({ viewport: vp, locale: 'fr-CH', hasTouch: label === 'telephone' }); const page = await ctx.newPage();
    page.on('pageerror', e => errs.push(`${section} ${e.message}`)); page.on('console', m => { if (m.type() === 'error') errs.push(`${section} ${m.text()}`); });
    page.on('dialog', d => d.accept());
    await page.goto(BASE + '/login'); await page.fill('input[name=username]', 'admin'); await page.fill('input[name=password]', PW);
    await Promise.all([page.waitForNavigation(), page.click('button')]);

    // 1. Écran « Relevés UBS » : l'invitation à redéposer, avec le nombre
    await page.goto(BASE + '/fin-annee');
    check('invitation visible', await visible(page, '#finInvitationOrdres'));
    const inv = await page.locator('#finInvitationOrdres').innerText();
    check('invitation : « 4 ordres groupés ne sont pas encore découpés en factures »', /4 ordres groupés ne sont pas encore découpés en factures/.test(inv), inv);
    check('invitation : « redéposez ci-dessous les relevés CSV déjà importés »', inv.includes('redéposez ci-dessous les relevés CSV déjà importés'), inv);
    check('pas de débordement horizontal (Relevés UBS)', await debordement(page) <= 1, await debordement(page));
    await capture(page, '1-importer-invitation', '#releves');

    // 2. (téléphone) « Ventiler » à la main avant le redépôt : somme fausse -> lignes gardées, ce qui manque est dit
    if (label === 'telephone') {
      await page.goto(BASE + `/fin-annee/mouvement/${ORDRE}`);
      check('fiche de l\'ordre groupé : conseil « redéposez ce relevé CSV »', (await texte(page)).includes('redéposez ce relevé CSV'));
      await page.fill('#vm1', "800.00"); await page.fill('#vl1', 'Fournisseur Delta Sàrl');
      await page.fill('#vm2', "420,50"); await page.fill('#vl2', 'Imprimerie Epsilon SA');
      await page.fill('#vm3', "-100"); await page.fill('#vl3', 'Zeta Conseil');
      await Promise.all([page.waitForNavigation({ waitUntil: 'load' }), page.locator('#formVentiler button').click()]);
      const t = await texte(page);
      check('somme fausse : « il manque 50.00 CHF »', t.includes('il manque 50.00 CHF'), t.slice(0, 400));
      check('somme fausse : les lignes tapées sont restées', (await page.inputValue('#vm2')) === '420,50' && (await page.inputValue('#vl3')) === 'Zeta Conseil');
      check('pas de débordement horizontal (fiche, somme fausse)', await debordement(page) <= 1, await debordement(page));
      await capture(page, '2-ventiler-somme-fausse');
      await page.goto(BASE + '/fin-annee');
    }

    // 3. Redéposer les deux relevés CSV d'un coup
    await page.setInputFiles('#fichierReleve', FICHIERS);
    await Promise.all([page.waitForNavigation({ waitUntil: 'load' }), page.locator('form[action="/fin-annee/releves/importer"] button').click()]);
    const res = await page.locator('#finResultat').innerText();
    check('message : « 4 ordres groupés découpés en 10 factures (fichiers déjà importés : rien d\'autre n\'a changé) »',
          res.includes("4 ordres groupés découpés en 10 factures (fichiers déjà importés : rien d'autre n'a changé)"), res);
    const cl = await page.locator('#finPartiesClassees').innerText();
    check('message : chaque facture est passée par le classement (4 classées d\'après vos règles)', /4 classées d'après vos règles/.test(cl), cl);
    check('plus d\'invitation après le redépôt', !(await visible(page, '#finInvitationOrdres')));
    await capture(page, '3-redepot-message', '#releves');

    // 4. L'ordre groupé découpé, avec le compte de chaque facture
    for (const [id, nom, attendus] of [[ORDRE, 'factures', ['Factures de cet ordre groupé (3)', '4400 — Prestations de tiers', 'à choisir']],
                                       [SALAIRES, 'salaires', ['Factures de cet ordre groupé (2)', '5000 — Salaires', 'proposé, à confirmer']]]) {
      await page.goto(BASE + `/fin-annee/mouvement/${id}`);
      const t = await texte(page);
      for (const a of attendus) check(`fiche ${nom} : « ${a} »`, t.includes(a), t.slice(0, 500));
      check(`fiche ${nom} : pas de débordement horizontal`, await debordement(page) <= 1, await debordement(page));
      await capture(page, `4-mouvement-decoupe-${nom}`, '#mouvement');
    }

    // 5. « À classer » : les factures avec leur compte proposé ; puis « Annuler » les deux redépôts (état remis pour le passage suivant)
    await page.goto(BASE + '/fin-annee/classement');
    check('À classer : une facture d\'ordre groupé avec son lien', (await page.locator('#tablePage a[href^="/fin-annee/mouvement/"]', { hasText: 'ordre groupé' }).count()) > 0);
    for (let k = 0; k < 2; k++) {
      const b = page.locator('#listeLots tr', { hasText: 'Ordres groupés découpés' }).locator('button').first();
      await Promise.all([page.waitForNavigation({ waitUntil: 'load' }), b.click()]);
    }
    await page.goto(BASE + '/fin-annee');
    check('après « Annuler » : les 4 ordres sont de nouveau entiers', /4 ordres groupés/.test(await page.locator('#finInvitationOrdres').innerText()));
    await ctx.close();
  }
  await browser.close();
  section = 'console'; check('aucune erreur JavaScript ni de politique de sécurité (CSP)', errs.length === 0, errs.join(' | '));
  const ko = results.filter(r => !r.ok).length;
  console.log(`\n${results.length - ko}/${results.length} PASS`);
  process.exit(ko ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
