// Captures BILLING-AUTRES-NEGATIF : brouillon avec la remise de l'exemple du propriétaire (22 j × 650 − 1 300, « 2 days offered », soumis à TVA 8,1 %) à 390 et 1280 de large,
// erreur « total nul », écran d'émission (contrôle 16), facture PDF d'essai émise (page 1 rendue en image par pdftoppm).
// Instance de test JETABLE (port 8766, jamais 8091/8092), base fictive neuve dans journaux/fonc/ (ignoré par git), un seul Chromium, instance arrêtée à la fin. Aucune donnée réelle.
// Usage : node capturer.js DOSSIER_SORTIE DOSSIER_BASE
const { chromium } = require('/root/node_modules/playwright');
const { spawn, execFileSync } = require('child_process'); const fs = require('fs'); const path = require('path');
const [OUT, DBDIR] = [process.argv[2], process.argv[3]]; const PORT = 8766, BASE = `http://127.0.0.1:${PORT}`, PW = 'synthetic-test-password';
const ROOT = path.resolve(__dirname, '../../../..');
if (!OUT || !DBDIR) throw new Error('usage : node capturer.js DOSSIER_SORTIE DOSSIER_BASE');
fs.mkdirSync(OUT, { recursive: true }); fs.mkdirSync(DBDIR, { recursive: true });
const DB = path.join(DBDIR, 'timebilling.db'); if (fs.existsSync(DB)) throw new Error('la base de capture doit être neuve : ' + DB);
const timer = setTimeout(() => { console.log('DELAI DEPASSE'); process.exit(3); }, 280000);
let ko = 0; const check = (nom, ok, d = '') => { if (!ok) ko++; console.log((ok ? 'PASS ' : 'FAIL ') + nom + (ok ? '' : ' — ' + String(d).slice(0, 300))); };
(async () => {
  const env = { PATH: process.env.PATH, SECRET_KEY: '1'.repeat(64), COOKIE_SECURE: '0', APP_PASSWORD: PW, DB_PATH: DB, INVOICE_CHECK_WORDS: '', ENV_LABEL: 'TEST', PYTHONDONTWRITEBYTECODE: '1' };
  const srv = spawn('/root/venvs/rc25-test-venv/bin/python', ['-I', '-m', 'gunicorn', '-w', '1', '--threads', '4', '-b', `127.0.0.1:${PORT}`, 'app.app:APP'], { cwd: ROOT, env, detached: true, stdio: 'ignore' });
  console.log('instance pid', srv.pid);
  const b = await chromium.launch();
  try {
    for (let i = 0; i < 60; i++) { try { const r = await fetch(BASE + '/login'); if (r.status < 500) break; } catch (e) {} await new Promise(r => setTimeout(r, 500)); }
    const ouvrir = async (W, H) => {
      const ctx = await b.newContext({ viewport: { width: W, height: H }, locale: 'fr-CH', deviceScaleFactor: 1 }); const p = await ctx.newPage(); const errs = [];
      p.on('pageerror', e => errs.push(e.message)); p.on('dialog', d => d.accept());
      await p.goto(BASE + '/login'); await p.fill('#loginUser', 'admin'); await p.fill('#loginPassword', PW); await p.click('form.loginbox button'); await p.waitForLoadState('networkidle');
      return { ctx, p, errs };
    };
    const calme = async p => { await p.waitForLoadState('networkidle'); for (const s of ['#imp-fermer', '#imp-rappel button']) { try { if (await p.locator(s).first().isVisible()) await p.locator(s).first().click({ timeout: 1500 }); } catch (e) {} } };
    // --- jeu fictif : émetteur, mandat 650 CHF/j TVA 8,1 %, 22 jours ouvrables de septembre 2026 à 8 h, brouillon avec la remise de l'exemple
    const A = await ouvrir(1280, 900); const post = (u, form) => A.p.request.post(BASE + u, { form });
    await post('/settings', { issuer_name: 'Bureau Exemple Sàrl', issuer_address: 'Rue de l\'Exemple 2\n1200 Genève', account_holder: 'Bureau Exemple Sàrl', iban: 'CH93 0076 2011 6238 5295 7',
                              payment_terms: 'Paiement à 30 jours sur le compte:', issuer_vat_number: 'CHE-000.000.000 TVA' });
    await post('/project', { name: 'Mandat Exemple', client: 'Client Exemple SA', po: 'PO-EX-1', rate: '650', day_hours: '8', vat: '8.1', ordered_days: '40', start_date: '2026-01-01', duration_months: '12',
                             project_number: 'NP-EX-1', client_legal_name: 'Client Exemple SA', client_legal_id: 'CHE-000.000.002', billing_address: 'Client Exemple SA\nAvenue de la Gare 12\n1003 Lausanne', dates_label: 'Septembre 2026' });
    const pid = ((await (await A.p.request.get(BASE + '/?tab=time')).text()).match(/<option value="(\d+)"[^>]*>Mandat Exemple</) || [])[1];
    check('mandat créé', !!pid);
    let jours = 0;
    for (let d = 1; d <= 30; d++) { const wd = new Date(Date.UTC(2026, 8, d)).getUTCDay(); if (wd === 0 || wd === 6) continue; jours++;
      await post('/entry', { work_date: `2026-09-${String(d).padStart(2, '0')}`, project_id: pid, entry_mode: 'duration', manual_hours: '8', description: 'travail fictif' }); }
    check('22 jours ouvrables saisis', jours === 22, jours);
    await post('/invoice', { project_id: pid, period_from: '2026-09-01', period_to: '2026-09-30', qty: '22', rounding: 'exact', rounding_step: '0.25', description: 'Production PM/DM - Projet - Exemple',
                             other_amount: '-1300', other_label: '2 days offered', other_vat_mode: 'soumis' });
    const iid = ((await (await A.p.request.get(BASE + '/?tab=archive')).text()).match(/\/invoice\/(\d+)\/edit/) || [])[1];
    check('brouillon avec remise créé', !!iid);
    // --- 1. brouillon, 1280 et 390
    const editeur = async (P, W, nom) => {
      await P.p.goto(BASE + `/invoice/${iid}/edit`); await calme(P.p); await P.p.waitForTimeout(600);
      const total = (await P.p.textContent('#tb-r-total')).replace(/\s/g, ' '), net = (await P.p.textContent('#tb-r-net')).replace(/\s/g, ' ');
      check(`${W} : total TTC 14 053,00 et HT après remise 13 000,00`, /14.053,00/.test(total) && /13.000,00/.test(net), total + ' / ' + net);
      const ordre = (await P.p.locator('#tb-recap tr:visible').allTextContents()).map(t => t.replace(/\s+/g, ' ').trim());
      check(`${W} : remise et TOTAL HT avant la TVA, ligne AUTRES cachée`, ordre.length === 5 && /^SOUS-TOTAL/.test(ordre[0]) && /^Remise « AUTRES »/.test(ordre[1]) && /^TOTAL HT après remise/.test(ordre[2])
            && /^TVA/.test(ordre[3]) && /^TOTAL TTC/.test(ordre[4]), ordre.join(' | '));
      check(`${W} : aucune erreur affichée`, !(await P.p.isVisible('#tb-r-warning')) && !(await P.p.textContent('#tb-r-error')).trim());
      check(`${W} : pas de défilement horizontal`, await P.p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), await P.p.evaluate(() => document.documentElement.scrollWidth));
      await P.p.screenshot({ path: path.join(OUT, `${nom}-brouillon-remise-${W}-page.png`), fullPage: true });
      await P.p.locator('#tb-r-total').evaluate(el => el.scrollIntoView({ block: 'center' }));      // au centre : jamais sous la barre de navigation du bas (téléphone)
      await P.p.screenshot({ path: path.join(OUT, `${nom}-brouillon-remise-${W}-totaux.png`) });
    };
    await editeur(A, 1280, '01');
    const M = await ouvrir(390, 844); await editeur(M, 390, '02');
    // --- 2. total nul : l'aperçu le dit sous les totaux, l'enregistrement est refusé avec le message en clair (rien n'est enregistré)
    const nul = async (P, W, nom) => {
      await P.p.goto(BASE + `/invoice/${iid}/edit`); await calme(P.p);
      await P.p.fill('#tb-other-amount', '-14300'); await P.p.waitForSelector('#tb-r-warning:not([hidden])', { timeout: 5000 });
      const w = await P.p.textContent('#tb-r-warning'); check(`${W} : aperçu « total nul » affiché`, /nul ou négatif/.test(w), w);
      await P.p.locator('#tb-r-warning').evaluate(el => el.scrollIntoView({ block: 'center' }));
      await P.p.screenshot({ path: path.join(OUT, `${nom}-erreur-total-nul-apercu-${W}.png`) });
      await P.p.click('button.wide[name=act][value=save]'); await P.p.waitForLoadState('networkidle');
      const body = await P.p.textContent('body'); check(`${W} : enregistrement refusé en clair`, /Brouillon non modifié : le total de la facture serait nul ou négatif/.test(body.replace(/\s+/g, ' ')));
      await P.p.evaluate(() => window.scrollTo(0, 0)); await P.p.screenshot({ path: path.join(OUT, `${nom}-erreur-total-nul-enregistrement-${W}.png`) });
    };
    await nul(A, 1280, '03'); await nul(M, 390, '04');
    // --- 3. écran d'émission (contrôle 16 vert), puis émission et PDF
    await A.p.goto(BASE + `/issue/${iid}`); await calme(A.p);
    const page16 = (await A.p.textContent('body')).replace(/\s+/g, ' ');
    check('écran d\'émission : contrôle 16 présent', /La remise « AUTRES » est complète et laisse un total positif/.test(page16));
    const c16 = A.p.locator('text=La remise « AUTRES » est complète').first(); await c16.scrollIntoViewIfNeeded(); await A.p.evaluate(() => window.scrollBy(0, -300));
    await A.p.screenshot({ path: path.join(OUT, '05-controles-emission-1280.png') });
    const r = await post(`/issue/${iid}`, { reliquat_treatment: 'reporte' }); check('émission', r.status() < 400, r.status());
    const pdf = await (await A.p.request.get(BASE + `/invoice/${iid}.pdf`)).body(); fs.writeFileSync(path.join(OUT, '06-facture-essai.pdf'), pdf);
    const txt = execFileSync('pdftotext', ['-layout', path.join(OUT, '06-facture-essai.pdf'), '-']).toString();
    // BILL-RC52 (choix du propriétaire 28.11.2026) : la remise AVANT la TVA, puis TOTAL HT, pour que la base de la TVA se lise
    check('PDF émis : remise avant la TVA, TOTAL HT, total', /SOUS-TOTAL\s+14 300,00 CHF[\s\S]*?2 days offered\s+-1 300,00 CHF[\s\S]*?TOTAL HT\s+13 000,00 CHF[\s\S]*?TAUX TVA\s+8,10%[\s\S]*?TVA\s+1 053,00 CHF[\s\S]*?TOTAL\s+14 053,00 CHF/.test(txt)
          && !/AUTRES/.test(txt.split('\f')[0]) && !/BROUILLON/.test(txt.split('\f')[0]), txt.slice(0, 400));
    execFileSync('pdftoppm', ['-png', '-r', '110', '-f', '1', '-l', '1', '-singlefile', path.join(OUT, '06-facture-essai.pdf'), path.join(OUT, '06-facture-essai-page1')]);
    check('erreurs JavaScript', !A.errs.length && !M.errs.length, A.errs.concat(M.errs).join(' | '));
  } finally {
    await b.close(); try { process.kill(-srv.pid, 'SIGTERM'); } catch (e) {} clearTimeout(timer);
    console.log(ko ? `ÉCHECS : ${ko}` : 'TOUT PASSE');
  }
})().catch(e => { console.log('ERREUR', e.message); process.exitCode = 2; });
