// Captures BILL-AP-CAPTURES : instance de test (drapeau allumé SEULEMENT ici), base jetable copiée par largeur, arrêt par le PID/groupe lancé ici.
// Usage : node capturer.js DOSSIER_BASE_SEMEE DOSSIER_SORTIE LARGEUR
const { chromium } = require('/root/node_modules/playwright');
const { spawn, execFileSync } = require('child_process'); const fs = require('fs'); const os = require('os'); const path = require('path');
const [SEED, OUT, W] = [process.argv[2], process.argv[3], Number(process.argv[4])]; const PORT = 8765, BASE = `http://127.0.0.1:${PORT}`;
const H = W >= 1000 ? 900 : 844; const timer = setTimeout(() => { console.log('DELAI DEPASSE'); process.exit(3); }, 240000);
const DB = fs.mkdtempSync(path.join(os.tmpdir(), 'bill-ap-run-')); fs.copyFileSync(SEED + '/timebilling.db', DB + '/timebilling.db');
const log = (...a) => console.log(`[${W}]`, ...a);
(async () => {
  const env = { PATH: process.env.PATH, SECRET_KEY: '1'.repeat(64), COOKIE_SECURE: '0', APP_PASSWORD: 'synthetic-test-password', DB_PATH: DB + '/timebilling.db',
    INVOICE_CHECK_WORDS: '', AFFAIRES_PAIEMENTS_ENABLED: '1', ENV_LABEL: 'TEST', PYTHONDONTWRITEBYTECODE: '1' };
  const srv = spawn('/root/venvs/rc25-test-venv/bin/python', ['-I', '-m', 'gunicorn', '-w', '1', '--threads', '4', '-b', `127.0.0.1:${PORT}`, 'app.app:APP'], { cwd: '/root/billing-mdp', env, detached: true, stdio: 'ignore' });
  const b = await chromium.launch();
  try {
    for (let i = 0; i < 60; i++) { try { const r = await fetch(BASE + '/login'); if (r.status < 500) break; } catch (e) {} await new Promise(r => setTimeout(r, 500)); }
    const ctx = await b.newContext({ viewport: { width: W, height: H } }); const p = await ctx.newPage();
    const shot = async (name, o = {}) => { await p.waitForLoadState('networkidle'); await p.screenshot({ path: `${OUT}/${W}-${name}.png`, fullPage: !o.viewport }); log('capture', name); };
    const login = async () => { await p.goto(BASE + '/login'); await p.fill('#loginUser', 'admin'); await p.fill('#loginPassword', 'synthetic-test-password'); await p.click('form.loginbox button'); await p.waitForLoadState('networkidle'); };
    const logout = async () => { await p.goto(BASE + '/logout'); await p.waitForLoadState('networkidle'); };
    const step = async (nom, f) => { try { await f(); } catch (e) { log('ECHEC', nom, e.message.split('\n')[0]); } };
    // connexions successives : QR-facture, sauvegarde, puis impayés (un seul pop-up par connexion)
    let trouve = false;
    for (let k = 1; k <= 4 && !trouve; k++) {
      await login(); trouve = (await p.locator('#imp-rappel').count()) > 0;
      await shot(trouve ? '04-popup-relance-hebdomadaire' : `00-connexion${k}-autre-popup-ou-aucun`, { viewport: true }); log('connexion', k, trouve ? 'popup relance' : 'pas de relance');
      if (!trouve) await logout();
    }
    const ids = await p.$$eval('#imp-rappel li', l => l.map(x => x.dataset.facture)); log('relances', ids.length, ids.join(','));
    if (W >= 1000 && ids.length) { const r = await ctx.request.get(`${BASE}/facture/${ids[0]}/relance.pdf`); fs.writeFileSync(`${OUT}/relance-exemple-${ids[0]}.pdf`, await r.body()); log('pdf relance', r.status()); }
    await step('fermer popup', async () => { await p.click('#imp-fermer', { timeout: 3000 }); });
    await p.goto(BASE + '/'); await shot('02a-premiere-page-avant-cloture');
    await p.goto(BASE + '/?tab=mandates'); await shot('01a-detail-mandats-avant');
    await step('cloture', async () => {
      const row = p.locator('details.aff-close', { has: p.locator('summary') }).filter({ has: p.locator('xpath=../../..') }).first();
      const delta = p.locator('tr', { hasText: 'Mandat Delta (fictif)' }).locator('details.aff-close').first();
      await delta.scrollIntoViewIfNeeded(); await delta.locator('summary').click(); await shot('01b-cloture-confirmation-ouverte'); await delta.locator('xpath=ancestor::tr').screenshot({ path: `${OUT}/${W}-01c-zoom-ligne-cloture.png` });
      await delta.locator('input[name=note]').fill('Affaire terminée (donnée fictive)'); await delta.locator('button[type=submit]').click(); await p.waitForLoadState('networkidle');
    });
    await p.goto(BASE + '/'); await shot('02b-premiere-page-apres-cloture');
    await p.goto(BASE + '/?tab=mandates&aff=cloturees'); await shot('02c-affaires-cloturees-rouvrir');
    await p.goto(BASE + '/paiements'); await shot('03a-paiements-a-confirmer');
    await step('payee', async () => { await p.locator('input[name=paid_on]').first().fill('2026-06-20'); await p.locator('button:has-text("Payée le")').first().click(); await p.waitForLoadState('networkidle'); });
    await shot('03b-paiements-apres-reponse');
    await step('corriger', async () => { await p.locator('text=Corriger').first().click({ timeout: 4000 }); }); await shot('03c-paiements-corriger');
    const Q = W >= 1000 ? '/' : '/?tab=mandates'; await p.goto(BASE + Q);
    await step('quittance', async () => {
      const red = p.locator('[data-quittance=red]:visible').first(); await red.scrollIntoViewIfNeeded(); await shot('06a-message-rouge');
      await red.locator('input[name=reason]').fill('Dépassement accepté par le client (fictif)'); await red.locator('button[type=submit]').click(); await p.waitForLoadState('networkidle');
    });
    await p.goto(BASE + Q); await shot('06b-message-quittance-gris');
    execFileSync('/root/venvs/rc25-test-venv/bin/python', ['-I', '/root/billing-mdp/docs/captures-affaires-paiements/outils/ajouter_saisie.py', DB, 'Mandat Gamma (fictif)', '2026-11-18', '8']);
    await p.goto(BASE + Q); await shot('06c-message-aggrave');
  } catch (e) { log('ERREUR', e.message.split('\n').slice(0, 4).join(' | ')); }
  finally { await b.close(); try { process.kill(-srv.pid, 'SIGTERM'); } catch (e) {} await new Promise(r => setTimeout(r, 2500)); try { process.kill(-srv.pid, 'SIGKILL'); } catch (e) {} log('instance arrêtée (pid', srv.pid, ')'); clearTimeout(timer); }
})();
