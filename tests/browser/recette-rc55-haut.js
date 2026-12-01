// BILL-RC55-HAUT — après un clic dans Fin d'année, la page suivante s'affiche EN HAUT (window.scrollY == 0) et le message de confirmation est visible à l'écran.
// Lancé par tests/browser/recette-rc55-haut.py (instance JETABLE, données inventées). Jamais la production (8091), jamais le staging (8092).
// Chromium et WebKit (moteur de Safari), bureau et téléphone. OUT_DIR=… : captures de chaque écran après le clic.
const { chromium, webkit } = require('/root/node_modules/playwright');
const path = require('path');
const BASE = process.env.BASE_URL, PW = process.env.RECETTE_PW, OUT = process.env.OUT_DIR || '';
if (!BASE || /:(8091|8092)\b/.test(BASE)) throw new Error('BASE_URL : instance de test jetable seulement (ni 8091 ni 8092)');
const results = []; let section = '';
const check = (name, ok, detail = '') => { results.push({ section, name, ok: !!ok }); console.log((ok ? 'PASS ' : 'FAIL ') + `[${section}] ${name}` + (ok ? '' : ' — ' + String(detail).slice(0, 300))); };

const enBas = page => page.evaluate(() => { window.scrollTo(0, document.documentElement.scrollHeight); return window.scrollY; });
// clic qui envoie un formulaire (POST puis redirection) : attend la nouvelle page complètement chargée
const cliquer = async (page, loc) => { await Promise.all([page.waitForNavigation({ waitUntil: 'load' }), loc.click()]); await page.waitForTimeout(150); };
const etat = page => page.evaluate(() => {
  const msg = document.querySelector('#contenu>.pagebar+.msg');                 // le message de confirmation (_flash.html), juste sous « ← Retour »
  const r = msg ? msg.getBoundingClientRect() : null;
  return { y: window.scrollY, url: location.href, msg: msg ? msg.textContent.trim().slice(0, 120) : '', visible: !!r && r.top >= 0 && r.bottom <= window.innerHeight && r.height > 0 };
});

async function verifier(page, nom, attendu, avant) {
  const e = await etat(page);
  check(`${nom} : la page était descendue avant le clic`, avant > 300, `scrollY avant = ${avant}`);
  check(`${nom} : nouvelle page en haut (scrollY == 0)`, e.y === 0, `scrollY = ${e.y}`);
  check(`${nom} : adresse sans ancre (#)`, !e.url.includes('#'), e.url);
  check(`${nom} : message « ${attendu} » visible à l'écran`, e.msg.includes(attendu) && e.visible, JSON.stringify(e));
  if (OUT) await page.screenshot({ path: path.join(OUT, `rc55-haut-${section.replace(/\W+/g, '-')}-${nom.replace(/\W+/g, '-')}.png`) });
}

(async () => {
  const errs = [];
  for (const [moteur, type] of [['chromium', chromium], ['webkit', webkit]]) {
    let browser;
    try { browser = await type.launch(); } catch (e) { section = moteur; check(`${moteur} démarre sur cette machine`, false, String(e.message).split('\n')[0]); continue; }
    for (const [label, vp] of [['bureau', { width: 1280, height: 800 }], ['telephone', { width: 390, height: 844 }]]) {
      section = `${moteur} ${label}`;
      const ctx = await browser.newContext({ viewport: vp, locale: 'fr-CH', hasTouch: label === 'telephone' }); const page = await ctx.newPage();
      page.on('pageerror', e => errs.push(`${section} ${e.message}`)); page.on('console', m => { if (m.type() === 'error') errs.push(`${section} ${m.text()}`); });
      page.on('dialog', d => d.accept());
      await page.goto(BASE + '/login'); await page.fill('input[name=username]', 'admin'); await page.fill('input[name=password]', PW);
      await Promise.all([page.waitForNavigation(), page.click('button')]);

      // 1. « À classer » › « Valider la page » du BAS (deux fois : la 2e fois depuis la même adresse que la redirection)
      for (const fois of [1, 2]) {
        if (fois === 1) await page.goto(BASE + '/fin-annee/classement');
        const avant = await enBas(page);
        await cliquer(page, page.locator('#validerBas'));
        await verifier(page, `À classer › Valider la page (bas, ${fois})`, 'Page validée', avant);
      }
      // 2. « À classer » › « Annuler » d'un geste (en bas de page)
      { await page.goto(BASE + '/fin-annee/classement'); const avant = await enBas(page);
        await cliquer(page, page.locator('#listeLots button').first());
        await verifier(page, 'À classer › Annuler (Derniers gestes)', 'Geste annulé', avant); }
      // 3. « Tiers et règles » › « Changer » sur le dernier tiers de la liste
      { await page.goto(BASE + '/fin-annee/tiers');
        const f = page.locator('#listeTiers form').last(); await f.scrollIntoViewIfNeeded(); await enBas(page);
        const sel = f.locator('select'); const vals = await sel.locator('option').evaluateAll(o => o.map(x => x.value).filter(Boolean));
        const cur = await sel.inputValue(); await sel.selectOption(vals.find(v => v !== cur));
        const avant = await page.evaluate(() => window.scrollY);
        await cliquer(page, f.locator('button'));
        await verifier(page, 'Tiers et règles › Changer', 'Compte du tiers changé', avant); }
      // 4. « Relecture » › « Classer comme la fiduciaire » sur la DERNIÈRE ligne en écart
      { await page.goto(BASE + '/fin-annee/relecture'); const avant = await enBas(page);
        await cliquer(page, page.locator('form[action$="/fiduciaire"] button').last());
        await verifier(page, 'Relecture › Classer comme la fiduciaire', 'Classé comme la fiduciaire', avant); }
      // 5. « Relecture » › « Annuler » (Derniers gestes, en bas)
      { await page.goto(BASE + '/fin-annee/relecture?filtre=tous'); const avant = await enBas(page);
        await cliquer(page, page.locator('form[action*="/annuler"] button').first());
        await verifier(page, 'Relecture › Annuler (Derniers gestes)', 'Geste annulé', avant); }
      await ctx.close();
    }
    // 6. le navigateur REDESCEND la page au chargement (ce que font Safari et Firefox quand l'adresse d'arrivée est celle de départ) : elle revient en haut quand
    //    un message est affiché ; sans message (simple visite), la position choisie par le navigateur est respectée.
    { section = `${moteur} restauration imitée`;
      const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, locale: 'fr-CH' }); const page = await ctx.newPage();
      page.on('pageerror', e => errs.push(`${section} ${e.message}`)); page.on('dialog', d => d.accept());
      await page.goto(BASE + '/login'); await page.fill('input[name=username]', 'admin'); await page.fill('input[name=password]', PW);
      await Promise.all([page.waitForNavigation(), page.click('button')]);
      await ctx.addInitScript(() => { if (!location.pathname.startsWith('/fin-annee')) return; const bas = () => window.scrollTo(0, document.documentElement.scrollHeight);
        document.addEventListener('DOMContentLoaded', bas); window.addEventListener('load', bas); });
      await page.goto(BASE + '/fin-annee/tiers'); await page.waitForTimeout(150);
      const sansMsg = await page.evaluate(() => window.scrollY);
      check('sans message : la position imposée par le navigateur est respectée (rien ne force le haut)', sansMsg > 300, `scrollY = ${sansMsg}`);
      const f = page.locator('#listeTiers form').last(); const sel = f.locator('select');
      const vals = await sel.locator('option').evaluateAll(o => o.map(x => x.value).filter(Boolean)); const cur = await sel.inputValue(); await sel.selectOption(vals.find(v => v !== cur));
      await cliquer(page, f.locator('button')); await page.waitForTimeout(150);
      await verifier(page, 'Tiers et règles › Changer, page redescendue par le navigateur', 'Compte du tiers changé', sansMsg);
      await page.goto(BASE + '/fin-annee/classement?filtre=a_valider&page=1');
      const avant = await page.evaluate(() => window.scrollY);
      await cliquer(page, page.locator('#validerBas')); await page.waitForTimeout(150);
      await verifier(page, 'À classer › Valider la page, même adresse, page redescendue par le navigateur', 'Page validée', avant);
      await ctx.close(); }
    await browser.close();
  }
  section = 'console'; check('aucune erreur JavaScript ni de politique de sécurité (CSP)', errs.length === 0, errs.join(' | '));
  const ko = results.filter(r => !r.ok).length;
  console.log(`\n${results.length - ko}/${results.length} PASS`);
  process.exit(ko ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
