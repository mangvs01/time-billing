// Captures BILL-AP-AFFICHAGE-1280 : « Détail des mandats » (message rouge, gris) et « Position des mandats actifs » (boîte orange, avant / après confirmation).
// Instance de test (drapeau allumé SEULEMENT ici, port 8765), base jetable fictive copiée, arrêt par le groupe de processus lancé ici. Aucune donnée réelle.
// Usage : node capturer_affichage.js DOSSIER_BASE_SEMEE DOSSIER_SORTIE LARGEUR PREFIXE      (PREFIXE = avant | apres)
const { chromium } = require('/root/node_modules/playwright');
const { spawn } = require('child_process'); const fs = require('fs'); const os = require('os'); const path = require('path');
const [SEED, OUT, W, PRE] = [process.argv[2], process.argv[3], Number(process.argv[4]), process.argv[5]]; const PORT = 8765, BASE = `http://127.0.0.1:${PORT}`;
const H = W >= 1000 ? 900 : 844; const timer = setTimeout(() => { console.log('DELAI DEPASSE'); process.exit(3); }, 280000);
const DB = fs.mkdtempSync(path.join(os.tmpdir(), 'bill-ap-aff-run-')); fs.copyFileSync(SEED + '/timebilling.db', DB + '/timebilling.db');
const lignes = []; const log = (...a) => { const s = `[${W}/${PRE}] ` + a.join(' '); console.log(s); lignes.push(s); };
const LANCEMENT = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Zurich' }).format(new Date());
(async () => {
  const env = { PATH: process.env.PATH, SECRET_KEY: '1'.repeat(64), COOKIE_SECURE: '0', APP_PASSWORD: 'synthetic-test-password', DB_PATH: DB + '/timebilling.db',
    INVOICE_CHECK_WORDS: '', AFFAIRES_PAIEMENTS_ENABLED: '1', AFFAIRES_PAIEMENTS_LANCEMENT: LANCEMENT, ENV_LABEL: 'TEST', PYTHONDONTWRITEBYTECODE: '1' };
  const srv = spawn('/root/venvs/rc25-test-venv/bin/python', ['-I', '-m', 'gunicorn', '-w', '1', '--threads', '4', '-b', `127.0.0.1:${PORT}`, 'app.app:APP'], { cwd: '/root/billing-mdp', env, detached: true, stdio: 'ignore' });
  log('instance pid', srv.pid);
  const b = await chromium.launch();
  try {
    for (let i = 0; i < 60; i++) { try { const r = await fetch(BASE + '/login'); if (r.status < 500) break; } catch (e) {} await new Promise(r => setTimeout(r, 500)); }
    const ctx = await b.newContext({ viewport: { width: W, height: H }, locale: 'fr-CH' }); const p = await ctx.newPage();
    await p.goto(BASE + '/login'); await p.fill('#loginUser', 'admin'); await p.fill('#loginPassword', 'synthetic-test-password'); await p.click('form.loginbox button'); await p.waitForLoadState('networkidle');
    const calme = async () => { await p.waitForLoadState('networkidle'); for (const s of ['#imp-fermer', '#imp-rappel button']) { try { if (await p.locator(s).first().isVisible()) await p.locator(s).first().click({ timeout: 1500 }); } catch (e) {} } };
    const aller = async () => { await p.goto(BASE + '/?tab=mandates'); await calme(); };
    // mesure : le bouton / champ est-il entièrement visible et atteignable (rien ne le recouvre), dans la fenêtre ET dans son conteneur défilant ?
    const mesure = async (nom, loc) => {
      const n = await loc.count(); if (!n) { log('MESURE', nom, ': absent'); return; }
      await loc.first().scrollIntoViewIfNeeded();
      const r = await loc.first().evaluate(el => {
        const bb = el.getBoundingClientRect(); const cx = bb.left + bb.width / 2, cy = bb.top + bb.height / 2; const top = document.elementFromPoint(cx, cy);
        let c = el.parentElement, clip = null; while (c) { const s = getComputedStyle(c); if (/(auto|scroll|hidden)/.test(s.overflowX) && c !== document.body && c !== document.documentElement) { clip = c.getBoundingClientRect(); break; } c = c.parentElement; }
        const dansClip = clip ? (bb.left >= clip.left - 0.5 && bb.right <= clip.right + 0.5) : true;
        return { x: Math.round(bb.left), w: Math.round(bb.width), fen: innerWidth, atteint: !!top && (top === el || el.contains(top)), dansFenetre: bb.left >= 0 && bb.right <= innerWidth + 0.5, dansConteneur: dansClip, coupeParSoi: el.scrollWidth > el.clientWidth + 1, texte: (el.innerText || el.value || el.placeholder || '').trim().slice(0, 40) };
      });
      log('MESURE', nom, JSON.stringify(r));
    };
    const debord = async (quand) => { const r = await p.evaluate(() => ({ scrollW: document.documentElement.scrollWidth, clientW: document.documentElement.clientWidth })); log('DEBORDEMENT PAGE', quand, JSON.stringify(r), r.scrollW > r.clientW ? 'OUI' : 'non'); };
    const zoneRangee = async (nom, nomMandat) => {   // rangée du mandat + éventuelle rangée de confirmation juste dessous
      const row = p.locator('section.p-detail tr', { hasText: nomMandat }).first(); const bb = await row.boundingBox(); if (!bb) { log('zone', nom, ': rangée introuvable'); return; }
      const nxt = await row.evaluate(el => { const n = el.nextElementSibling; if (!n) return null; const r = n.getBoundingClientRect(); return n.querySelector('td[colspan]') ? { y: r.top + scrollY, h: r.height } : null; });
      const y0 = bb.y + await p.evaluate(() => scrollY); const y1 = nxt ? nxt.y + nxt.h : y0 + bb.height; const sec = await p.locator('section.p-detail').first().boundingBox();
      await p.screenshot({ path: `${OUT}/${W}-${PRE}-${nom}.png`, fullPage: true, clip: { x: Math.max(0, sec.x), y: Math.max(0, y0 - 6), width: Math.min(sec.width, W - Math.max(0, sec.x)), height: y1 - y0 + 12 } }); log('capture', nom);
    };
    const panneau = async (nom, sel) => { await p.locator(sel).first().screenshot({ path: `${OUT}/${W}-${PRE}-${nom}.png` }); log('capture', nom); };

    // ---------- Détail des mandats : rouge non confirmé (premier message rouge = Mandat Gamma) ----------
    await aller(); await debord('Détail, rouge non confirmé');
    const D = 'section.p-detail';
    await p.locator(D + ' [data-quittance=red]').first().scrollIntoViewIfNeeded();
    await panneau('D1-detail-rouge-non-confirme-panneau', D); await zoneRangee('D1-detail-rouge-non-confirme-rangee', 'Mandat Gamma');
    await mesure('rouge : champ Motif', p.locator(D + ' [data-quittance=red] input[name=reason]'));
    await mesure('rouge : bouton Confirmer le dépassement', p.locator(D + ' [data-quittance=red] button[type=submit]'));
    for (const t of ['Saisies', 'Modifier', "Clôturer l'affaire"]) await mesure('rangée Gamma : bouton ' + t, p.locator(D + ' tr', { hasText: 'Mandat Gamma' }).first().locator(`a:has-text("${t}"), summary:has-text("${t}")`));
    // confirmation depuis le tableau
    await p.locator(D + ' [data-quittance=red] input[name=reason]').first().fill('Dépassement accepté par le client (fictif)', { timeout: 4000 }).catch(e => log('ECHEC saisie du motif :', e.message.split('\n')[0]));
    let ok = true; await p.locator(D + ' [data-quittance=red] button[type=submit]').first().click({ timeout: 5000 }).catch(e => { ok = false; log('ECHEC clic « Confirmer le dépassement » :', e.message.split('\n')[0]); });
    if (!ok) await p.locator(D + ' [data-quittance=red] form').first().evaluate(f => f.requestSubmit());
    await p.waitForLoadState('networkidle'); await aller(); await debord('Détail, confirmé (gris)');
    await p.locator(D + ' [data-quittance=confirmed]').first().scrollIntoViewIfNeeded();
    await panneau('D2-detail-gris-confirme-panneau', D); await zoneRangee('D2-detail-gris-confirme-rangee', 'Mandat Gamma');
    await mesure('gris : bouton Annuler la confirmation', p.locator(D + ' [data-quittance=confirmed] button[type=submit]'));
    for (const t of ['Saisies', 'Modifier', "Clôturer l'affaire"]) await mesure('rangée Gamma (gris) : bouton ' + t, p.locator(D + ' tr', { hasText: 'Mandat Gamma' }).first().locator(`a:has-text("${t}"), summary:has-text("${t}")`));

    // ---------- Position des mandats actifs : orange non confirmé puis confirmé (Mandat Beta : le rouge de Beta reste non confirmé juste dessous) ----------
    const P = 'section.p-balances';
    await aller(); await p.locator(P + ' [data-quittance=orange]').first().scrollIntoViewIfNeeded(); await debord('Position, orange');
    await panneau('P1-position-orange-non-confirme-panneau', P);
    const bet = p.locator(P + ' .bal', { hasText: 'Mandat Beta' }).first(); await bet.screenshot({ path: `${OUT}/${W}-${PRE}-P1-position-orange-non-confirme-beta.png` }); log('capture P1 beta');
    await mesure('orange : bouton Confirmer', bet.locator('[data-quittance=orange] button[type=submit]'));
    await bet.locator('[data-quittance=orange] input[name=reason]').fill('Jours supplémentaires acceptés (fictif)', { timeout: 4000 }).catch(e => log('ECHEC motif orange', e.message.split('\n')[0]));
    let ok2 = true; await bet.locator('[data-quittance=orange] button[type=submit]').click({ timeout: 5000 }).catch(e => { ok2 = false; log('ECHEC clic orange', e.message.split('\n')[0]); });
    if (!ok2) await bet.locator('[data-quittance=orange] form').evaluate(f => f.requestSubmit());
    await p.waitForLoadState('networkidle'); await aller();
    const bet2 = p.locator(P + ' .bal', { hasText: 'Mandat Beta' }).first(); await bet2.scrollIntoViewIfNeeded();
    await panneau('P2-position-orange-confirme-panneau', P); await bet2.screenshot({ path: `${OUT}/${W}-${PRE}-P2-position-orange-confirme-beta.png` }); log('capture P2 beta');
    await mesure('orange confirmé : bouton Annuler', bet2.locator('.quittance-ok button[type=submit]'));
    await debord('Position, orange confirmé');
    // comparaison : la boîte rouge « Dépassement à examiner » (Mandat Beta confirmée aussi : on prend Epsilon/Beta selon l'état)
    const bb = await p.locator(P + ' .bal').evaluateAll(els => els.map(e => ({ n: e.querySelector('b a')?.textContent, orange: !!e.querySelector('[data-quittance=orange]'), conf: e.querySelectorAll('[data-quittance=confirmed]').length, rouge: !!e.querySelector('[data-quittance=red]') })));
    log('ETAT Position', JSON.stringify(bb));
  } catch (e) { log('ERREUR', e.message.split('\n').slice(0, 4).join(' | ')); }
  finally { await b.close(); try { process.kill(-srv.pid, 'SIGTERM'); } catch (e) {} await new Promise(r => setTimeout(r, 2500)); try { process.kill(-srv.pid, 'SIGKILL'); } catch (e) {} log('instance arrêtée (pid', srv.pid, ')'); fs.writeFileSync(`${OUT}/mesures-${PRE}-${W}.txt`, lignes.join('\n') + '\n'); clearTimeout(timer); }
})();
