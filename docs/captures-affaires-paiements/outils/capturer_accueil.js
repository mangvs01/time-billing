// Captures BILL-AP-AFFICHAGE-1280 : page d'accueil et onglet Mandats à 390 px, drapeau allumé, base jetable fictive, instance de test 8765 seulement.
// Usage : node capturer_accueil.js DOSSIER_BASE_SEMEE DOSSIER_SORTIE LARGEUR PREFIXE DOSSIER_CODE      (DOSSIER_CODE = racine du code à servir : copie de HEAD pour « avant », le dépôt pour « apres »)
const { chromium } = require('/root/node_modules/playwright');
const { spawn } = require('child_process'); const fs = require('fs'); const os = require('os'); const path = require('path');
const [SEED, OUT, W, PRE, CODE] = [process.argv[2], process.argv[3], Number(process.argv[4]), process.argv[5], process.argv[6]]; const PORT = 8765, BASE = `http://127.0.0.1:${PORT}`;
const timer = setTimeout(() => { console.log('DELAI DEPASSE'); process.exit(3); }, 200000);
const DB = fs.mkdtempSync(path.join(os.tmpdir(), 'bill-ap-acc-run-')); fs.copyFileSync(SEED + '/timebilling.db', DB + '/timebilling.db');
const LANCEMENT = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Zurich' }).format(new Date());
(async () => {
  const env = { PATH: process.env.PATH, SECRET_KEY: '1'.repeat(64), COOKIE_SECURE: '0', APP_PASSWORD: 'synthetic-test-password', DB_PATH: DB + '/timebilling.db',
    INVOICE_CHECK_WORDS: '', AFFAIRES_PAIEMENTS_ENABLED: '1', AFFAIRES_PAIEMENTS_LANCEMENT: LANCEMENT, ENV_LABEL: 'TEST', PYTHONDONTWRITEBYTECODE: '1' };
  const srv = spawn('/root/venvs/rc25-test-venv/bin/python', ['-I', '-m', 'gunicorn', '-w', '1', '--threads', '4', '-b', `127.0.0.1:${PORT}`, 'app.app:APP'], { cwd: CODE, env, detached: true, stdio: 'ignore' });
  console.log('instance pid', srv.pid, 'code', CODE);
  const b = await chromium.launch();
  try {
    for (let i = 0; i < 60; i++) { try { const r = await fetch(BASE + '/login'); if (r.status < 500) break; } catch (e) {} await new Promise(r => setTimeout(r, 500)); }
    const ctx = await b.newContext({ viewport: { width: W, height: 844 }, locale: 'fr-CH' }); const p = await ctx.newPage();
    await p.goto(BASE + '/login'); await p.fill('#loginUser', 'admin'); await p.fill('#loginPassword', 'synthetic-test-password'); await p.click('form.loginbox button'); await p.waitForLoadState('networkidle');
    for (const [nom, url] of [['A1-accueil', '/'], ['A2-onglet-mandats', '/?tab=mandates']]) {
      await p.goto(BASE + url); await p.waitForLoadState('networkidle');
      for (const s of ['#imp-fermer']) { try { if (await p.locator(s).first().isVisible()) await p.locator(s).first().click({ timeout: 1500 }); } catch (e) {} }
      const r = await p.evaluate(() => ({ scrollW: document.documentElement.scrollWidth, clientW: document.documentElement.clientWidth }));
      console.log(nom, JSON.stringify(r), r.scrollW > r.clientW ? 'DEBORDE' : 'pas de débordement');
      await p.screenshot({ path: `${OUT}/${W}-${PRE}-${nom}.png`, fullPage: true });
    }
  } catch (e) { console.log('ERREUR', e.message.split('\n').slice(0, 4).join(' | ')); }
  finally { await b.close(); try { process.kill(-srv.pid, 'SIGTERM'); } catch (e) {} await new Promise(r => setTimeout(r, 2500)); try { process.kill(-srv.pid, 'SIGKILL'); } catch (e) {} console.log('instance arrêtée (pid', srv.pid, ')'); clearTimeout(timer); }
})();
