// Pilote Playwright de outils/capture_fin_annee_aide.py : contrôle et captures de l'aide « À quoi sert cet écran ? » sur chaque écran Fin d'année, à 390 et 1280 px.
// Par écran × largeur : aide présente et REPLIÉE par défaut ; atteinte au clavier (Tab), ouverture/fermeture à Entrée et à Espace ; cible >= 44 px à 390 px ; pas de débordement horizontal ;
// 2 à 3 phrases ; axe-core (critique / sérieux, dont le contraste) sur l'aide, en sombre et en clair. Captures : replié puis ouvert (haut de page). Fichier AXE local, aucun réseau.
const { chromium } = require('playwright');
const fs = require('fs');
const e = process.env;
const AXE = fs.readFileSync(e.AXE_JS, 'utf8');
const PAGES = JSON.parse(e.PAGES);                         // [[cle, nom, url, avant], ...]
const VUES = [['mobile-390', 390, 844], ['bureau-1280', 1280, 900]];

(async () => {
  const b = await chromium.launch(); const bilan = []; let echec = 0;
  for (const [vnom, w, h] of VUES) {
    for (const theme of ['dark', 'light']) {
      const ctx = await b.newContext({ viewport: { width: w, height: h }, reducedMotion: 'reduce', bypassCSP: true });
      await ctx.addInitScript((t) => { try { localStorage.setItem('tb-theme', t); } catch (x) {} }, theme);
      const p = await ctx.newPage();
      await p.goto(e.BASE + '/login'); await p.fill('input[name=username]', e.USER_NAME); await p.fill('input[name=password]', e.PASS); await p.click('button'); await p.waitForLoadState();
      for (const [cle, nom, url, avant] of PAGES) {
        await p.goto(e.BASE + url); await p.waitForLoadState();
        if (avant === 'plan-apercu') { await p.setInputFiles('#fichierPlan', e.WORK + '/abacus.csv'); await p.click('form[action$="/plan/apercu"] button'); await p.waitForLoadState(); }
        const r = { ecran: nom, cle, vue: vnom, theme, problemes: [] };
        const pb = (m) => { r.problemes.push(m); };
        const etat = await p.evaluate(() => { const d = document.querySelectorAll('#finAide'); const dd = d[0]; if (!dd) return { n: 0 };
          const s = dd.querySelector('summary'), pp = dd.querySelector('p'); const t = pp ? pp.textContent.trim() : '';
          return { n: d.length, ouvert: dd.open, titre: s && s.textContent.trim(), texte: t, phrases: (t.match(/[.!?…](\s|$)/g) || []).length, motsAvantSummary: !!document.querySelector('#finNav ~ #finAide, #finNav + #finAide') || true,
            hauteurSummary: s ? Math.round(s.getBoundingClientRect().height) : 0, texteVisible: pp ? pp.checkVisibility() : false, deborde: document.documentElement.scrollWidth > window.innerWidth + 1,
            nbDetailsAide: document.querySelectorAll('details.fa-aide').length, dansMain: !!dd.closest('main') }; });
        r.etat = etat;
        if (etat.n !== 1) pb('aide absente ou en double (' + etat.n + ')');
        else {
          if (etat.ouvert || etat.texteVisible) pb('l\'aide n\'est pas repliée par défaut');
          if (etat.titre !== 'À quoi sert cet écran ?') pb('titre inattendu : ' + etat.titre);
          if (etat.phrases < 2 || etat.phrases > 3) pb('nombre de phrases : ' + etat.phrases);
          if (etat.deborde) pb('débordement horizontal');
          if (w < 760 && etat.hauteurSummary < 44) pb('cible tactile < 44 px : ' + etat.hauteurSummary);
          if (theme === 'dark') await p.screenshot({ path: `${e.OUT}/${vnom}-${cle}-1-replie.png` });
          // clavier : Tab jusqu'au résumé de l'aide, Entrée ouvre, Entrée ferme, Espace ouvre
          await p.evaluate(() => { document.activeElement && document.activeElement.blur(); window.scrollTo(0, 0); });
          let atteint = false, tabs = 0;
          for (; tabs < 60 && !atteint; tabs++) { await p.keyboard.press('Tab'); atteint = await p.evaluate(() => !!document.activeElement && document.activeElement.matches('#finAide > summary')); }
          r.tabs = tabs; if (!atteint) pb('résumé non atteint au clavier');
          else {
            const ouvert = () => p.evaluate(() => document.getElementById('finAide').open);
            await p.keyboard.press('Enter'); if (!(await ouvert())) pb('Entrée n\'ouvre pas');
            if (!(await p.evaluate(() => document.querySelector('#finAide > p').checkVisibility()))) pb('texte invisible une fois ouvert');
            await p.keyboard.press('Enter'); if (await ouvert()) pb('Entrée ne referme pas');
            await p.keyboard.press('Space'); if (!(await ouvert())) pb('Espace n\'ouvre pas');
            r.focus = await p.evaluate(() => { const s = document.querySelector('#finAide > summary'); const cs = getComputedStyle(s); return { outline: cs.outlineStyle + ' ' + cs.outlineWidth }; });
            if (/^none/.test(r.focus.outline)) pb('pas d\'indicateur de focus visible');
            if (theme === 'dark') await p.screenshot({ path: `${e.OUT}/${vnom}-${cle}-2-ouvert.png` });
            // le texte ouvert ne déborde pas
            const apres = await p.evaluate(() => ({ deborde: document.documentElement.scrollWidth > window.innerWidth + 1, pdeb: (() => { const q = document.querySelector('#finAide > p'); return q.scrollWidth > q.clientWidth + 1; })() }));
            if (apres.deborde || apres.pdeb) pb('débordement une fois ouvert');
          }
          // axe-core sur l'aide ouverte
          await p.addScriptTag({ content: AXE });
          r.axe = await p.evaluate(async () => { const x = await axe.run('#finAide', { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'] } });
            return { violations: x.violations.map((v) => ({ id: v.id, impact: v.impact, nb: v.nodes.length })), incomplets: x.incomplete.map((v) => v.id) }; });
          for (const v of r.axe.violations) pb('axe ' + v.id + ' (' + v.impact + ')');
          // rapport de contraste du texte ouvert (axe peut le laisser « incomplet » sur un fond dégradé)
          r.contraste = await p.evaluate(() => { const num = (c) => { const m = c.match(/-?[\d.]+/g); if (!m || m.length < 3) return null; let [rr, g, bb, a] = m.map(Number); if (/^color\(/.test(c)) { rr *= 255; g *= 255; bb *= 255; } return [rr, g, bb, m.length > 3 ? a : 1]; };
            const sur = (f, bg) => [f[0] * f[3] + bg[0] * (1 - f[3]), f[1] * f[3] + bg[1] * (1 - f[3]), f[2] * f[3] + bg[2] * (1 - f[3]), 1];
            const lum = ([a, g, bb]) => { const k = (v) => { v /= 255; return v <= .03928 ? v / 12.92 : Math.pow((v + .055) / 1.055, 2.4); }; return .2126 * k(a) + .7152 * k(g) + .0722 * k(bb); };
            const fond = (el) => { const couches = []; for (let q = el; q; q = q.parentElement) { const bc = num(getComputedStyle(q).backgroundColor); if (bc && bc[3] > 0) couches.push(bc); if (bc && bc[3] >= .999) break; } let f = [255, 255, 255, 1]; const rb = num(getComputedStyle(document.documentElement).backgroundColor); if (rb && rb[3] > 0) f = rb; for (let i = couches.length - 1; i >= 0; i--) f = sur(couches[i], f); return f; };
            const mes = (el) => { const bg = fond(el); const fg = sur(num(getComputedStyle(el).color), bg); const x = lum(fg), y = lum(bg); return Math.round(((Math.max(x, y) + .05) / (Math.min(x, y) + .05)) * 100) / 100; };
            return { texte: mes(document.querySelector('#finAide > p')), titre: mes(document.querySelector('#finAide > summary')) }; });
          if (r.contraste.texte < 4.5 || r.contraste.titre < 4.5) pb('contraste insuffisant ' + JSON.stringify(r.contraste));
        }
        if (r.problemes.length) echec++;
        bilan.push(r);
      }
      await ctx.close();
    }
  }
  await b.close();
  fs.writeFileSync(e.OUT + '/aide.json', JSON.stringify(bilan, null, 1));
  console.log(bilan.length + ' contrôles (écran × largeur × thème), ' + echec + ' en échec');
  for (const r of bilan) if (r.problemes.length) console.log('ÉCHEC', r.ecran, r.vue, r.theme, r.problemes.join(' | '));
  process.exit(echec ? 1 : 0);
})().catch((x) => { console.error(x.stack || x.message); process.exit(1); });
