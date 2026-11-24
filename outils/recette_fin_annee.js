// Pilote Playwright de outils/recette_fin_annee.py : mêmes pages à 390 ou 1280 px selon VUE (mobile | bureau), sur la base fictive d'une année entière déjà préparée.
// BFA-RECETTE2 : l'aide courte ouverte, l'aperçu d'un plan de fiduciaire (Abacus fictif, rien n'est appliqué) et le simulateur « Et si ? » REMPLI ET ENVOYÉ par le formulaire (POST : l'adresse ne doit contenir aucune saisie).
const { chromium } = require('playwright');
const e = process.env;
(async () => {
  const b = await chromium.launch();
  const [nom, w, h] = e.VUE === 'bureau' ? ['bureau-1280', 1280, 900] : ['mobile-390', 390, 844];
  const ctx = await b.newContext({ viewport: { width: w, height: h } }); const p = await ctx.newPage();
  await p.goto(e.BASE + '/login'); await p.fill('input[name=username]', e.USER_NAME); await p.fill('input[name=password]', e.PASS); await p.click('button'); await p.waitForLoadState();
  const snap = async (n) => p.screenshot({ path: `${e.OUT}/${nom}-${n}.png`, fullPage: true });
  const pages = [['1-vue-ensemble', '/fin-annee/vue-ensemble?annee=2026'], ['2-releves', '/fin-annee'], ['3-paiements', '/fin-annee/paiements'], ['4-plan-comptable', '/fin-annee/comptes'],
                 ['5-grand-livre', '/fin-annee/grand-livre?annee=2026'], ['6-impot', '/fin-annee/impot?annee=2026'], ['7-tresorerie', '/fin-annee/tresorerie']];
  for (const [n, u] of pages) { await p.goto(e.BASE + u); await p.waitForLoadState(); await snap(n); }
  // aide courte : repliée par défaut, ouverte d'un clic
  await p.goto(e.BASE + '/fin-annee/vue-ensemble?annee=2026'); if (await p.locator('#finAide[open]').count()) throw new Error('aide ouverte par défaut');
  await p.locator('#finAide summary').click(); await p.waitForTimeout(150); if (!(await p.locator('#finAide[open]').count())) throw new Error('aide non ouverte au clic'); await snap('1b-vue-ensemble-aide-ouverte');
  // aperçu du plan d'une fiduciaire (export Abacus fictif) : « voici ce que j'ai compris », rien n'est enregistré
  await p.goto(e.BASE + '/fin-annee/comptes'); await p.setInputFiles('#fichierPlan', e.PLAN); await p.click('form[action$="/plan/apercu"] button'); await p.waitForLoadState();
  if (!(await p.locator('#apercu').count())) throw new Error('aperçu du plan absent'); await snap('4b-plan-apercu-abacus');
  // simulateur : formulaire rempli puis envoyé (POST)
  await p.goto(e.BASE + '/fin-annee/et-si?annee=2026'); await p.locator('#fiche-achat summary').click();
  await p.fill('#achat_prix', '3000'); await p.fill('#achat_mise_en_service', '2026-12-01'); await p.selectOption('#achat_categorie', 'amortissement.informatique');
  await p.click('#calc-achat'); await p.waitForLoadState();
  if (/prix|mise_en_service|categorie|3000/.test(p.url())) throw new Error('saisie dans l\'adresse : ' + p.url());
  await snap('8-et-si-achat');
  await ctx.close(); await b.close();
})().catch(x => { console.error(x.message); process.exit(1); });
