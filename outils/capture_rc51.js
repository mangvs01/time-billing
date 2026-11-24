// Pilote Playwright de capture_rc51.py (BILL-RC51-PREPARER) : rc51 drapeau allumé, base fictive déjà préparée ; une taille d'écran par lancement (VUE = 390 ou 1280).
// Seules lectures : connexion puis affichage des écrans (aucune saisie). Écrit les captures dans OUT et un petit relevé texte (ce que contient chaque écran) pour le rapport.
const { chromium } = require('playwright');
const fs = require('fs');
const e = process.env;
(async () => {
  const b = await chromium.launch();
  const w = e.VUE === '1280' ? 1280 : 390, h = e.VUE === '1280' ? 900 : 844;
  const ctx = await b.newContext({ viewport: { width: w, height: h } }); const p = await ctx.newPage();
  await p.goto(e.BASE + '/login'); await p.fill('input[name=username]', e.USER_NAME); await p.fill('input[name=password]', e.PASS); await p.click('button'); await p.waitForLoadState();
  const releve = {};
  const snap = async (nom, plein = true) => { await p.screenshot({ path: `${e.OUT}/${w}-${nom}.png`, fullPage: plein }); };
  const texte = async (sel) => (await p.locator(sel).first().innerText().catch(() => '')).replace(/\s+/g, ' ').trim();
  const debord = async () => p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  // Agrandissements à 390 px (une page pleine de 8 000 px n'est pas lisible) : une tranche de la page, entre deux repères ; la barre du bas (fixe) est masquée sur ces seuls fichiers.
  const haut = async (loc) => (await loc.first().evaluate(el => el.getBoundingClientRect().top + window.scrollY));
  const zoom = async (nom, debut, fin, marge = 0) => {
    await p.evaluate(() => { const s = document.querySelector('.sidebar'); if (s) s.style.visibility = 'hidden'; });
    const y0 = Math.max(0, (await haut(debut)) - 8), y1 = (await haut(fin)) + marge;
    await p.screenshot({ path: `${e.OUT}/${w}-${nom}.png`, fullPage: true, clip: { x: 0, y: y0, width: w, height: Math.max(50, y1 - y0) } });
    await p.evaluate(() => { const s = document.querySelector('.sidebar'); if (s) s.style.visibility = ''; });
  };

  // 1. menu : au téléphone, le menu « Plus » ouvert ; au bureau, la barre latérale (le bouton « Plus » n'existe pas à cette largeur) puis « Paramètres » (lien « Changer mon mot de passe »)
  await p.goto(e.BASE + '/?tab=dashboard'); await p.waitForLoadState();
  if (w === 390) {
    await p.click('#navMore'); await p.waitForSelector('#navMoreMenu:not([hidden])');
    releve.menu_plus = await texte('#navMoreMenu');
    releve.menu_plus_liens = await p.locator('#navMoreMenu a').evaluateAll(as => as.map(a => a.textContent.trim() + ' -> ' + a.getAttribute('href')));
    await snap('1-menu-plus', false);
  } else {
    releve.barre_laterale = await p.locator('.sidebar a').evaluateAll(as => as.map(a => a.textContent.trim() + ' -> ' + a.getAttribute('href')));
    releve.bouton_plus_visible = await p.locator('#navMore').isVisible();
    await snap('1-menu-barre-laterale', false);
    await p.goto(e.BASE + '/?tab=settings'); await p.waitForLoadState(); await p.locator('#acces').scrollIntoViewIfNeeded();
    releve.parametres_acces = await texte('#acces');
    await snap('1b-parametres-mot-de-passe', false);
  }
  // 2-5. écrans Fin d'année
  for (const [nom, url, sel] of [['2-vue-ensemble', '/fin-annee/vue-ensemble?annee=2026', 'main'], ['3-grand-livre', '/fin-annee/grand-livre?annee=2026', 'main'],
                                  ['4-impot', '/fin-annee/impot?annee=2026', 'main'], ['5-tresorerie', '/fin-annee/tresorerie?annee=2026', 'main']]) {
    const r = await p.goto(e.BASE + url); await p.waitForLoadState();
    releve[nom] = { statut: r.status(), titre: await p.title(), debordement_px: await debord(), extrait: (await texte(sel) || await texte('body')).slice(0, 1500) };
    if (nom === '3-grand-livre') { releve[nom].bilan = (await texte('#bilan, [id*=bilan]')).slice(0, 600); releve[nom].resultat = (await texte('#resultat, [id*=resultat]')).slice(0, 600); }
    if (nom === '5-tresorerie') releve[nom].fiscales = await texte('#tableFiscales');
    await snap(nom);
    if (w === 390 && nom === '3-grand-livre') {
      await zoom('3a-grand-livre-resultat', p.locator('#resultat'), p.locator('#bilan'));
      await zoom('3b-grand-livre-bilan', p.locator('#bilan'), p.locator('#ouverture'));
      await zoom('3c-grand-livre-travaux-en-cours', p.locator('#travaux'), p.locator('#carnet'));
    }
    if (w === 390 && nom === '4-impot') await zoom('4a-impot-haut', p.locator('body'), p.locator('#impots'));
    if (w === 390 && nom === '5-tresorerie') await zoom('5a-tresorerie-echeances', p.locator('#echeances'), p.locator('summary', { hasText: 'Ajouter une échéance' }), 40);      // fin : le bloc replié « Ajouter une échéance »
  }
  // 6. calendrier de décembre 2026 : l'acompte du 15.12 et le 3e pilier du 31.12, sans montant
  const r = await p.goto(e.BASE + '/calendrier?mois=2026-12'); await p.waitForLoadState();
  const corps = await texte('body');
  releve['6-calendrier'] = { statut: r.status(), debordement_px: await debord(), contient_acompte: corps.includes("Acompte d'impôt à payer"), contient_pilier: corps.includes('Versement au 3e pilier A prévu'),
    montant_visible: /3.?217|217[.,]45|7.?093|093[.,]10/.test(corps), extraits: corps.split(/(?=Acompte d'impôt à payer|Versement au 3e pilier A prévu)/).slice(1).map(x => x.slice(0, 260)) };
  await snap('6-calendrier');
  if (w === 390) await zoom('6a-calendrier-echeances', p.getByText('30 prochains jours'), p.getByText('Versement au 3e pilier A prévu', { exact: true }).last(), 220);
  fs.writeFileSync(`${e.OUT}/${w}-releve.json`, JSON.stringify(releve, null, 1));
  await ctx.close(); await b.close();
})().catch(x => { console.error(x.message); process.exit(1); });
