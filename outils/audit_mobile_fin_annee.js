// Pilote Playwright de outils/audit_mobile_fin_annee.py : passage téléphone et accessibilité de tous les écrans « Fin d'année » sur la base fictive.
// Pour chaque écran × largeur (390 / 1280) × thème (clair / sombre) : débordement horizontal, cibles tactiles < 44 px, axe-core (critique / sérieux),
// en-têtes de tableaux (scope, présence pour un lecteur d'écran), alignement des chiffres ; captures pleine page (thème sombre = thème par défaut).
// Lecture seule de l'application ; axe-core est lu depuis un fichier local (aucun réseau).
const { chromium } = require('playwright');
const fs = require('fs');
const e = process.env;
const AXE = fs.readFileSync(e.AXE_JS, 'utf8');
const PAGES = JSON.parse(e.PAGES);                    // [[nom, url], ...]
const VUES = [['mobile-390', 390, 844], ['bureau-1280', 1280, 900]];

// Mesures exécutées dans la page.
function mesures(largeur) {
  const vis = (el) => { const r = el.getBoundingClientRect(); const cs = getComputedStyle(el); return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none'; };
  const nom = (el) => { let s = el.tagName.toLowerCase(); if (el.id) s += '#' + el.id; else if (el.className && typeof el.className === 'string') s += '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.'); const t = (el.textContent || el.getAttribute('aria-label') || el.value || '').trim().replace(/\s+/g, ' ').slice(0, 40); return s + (t ? ' « ' + t + ' »' : ''); };
  const out = {};
  const de = document.documentElement;
  out.debord = { scrollWidth: de.scrollWidth, innerWidth: window.innerWidth, deborde: de.scrollWidth > window.innerWidth + 1 };
  // éléments qui dépassent à droite sans être dans un conteneur qui défile
  const hors = [];
  for (const el of document.querySelectorAll('body *')) {
    if (!vis(el)) continue; const r = el.getBoundingClientRect();
    if (r.right <= window.innerWidth + 1 && r.left >= -1) continue;
    let p = el.parentElement, defile = false;
    while (p && p !== document.body) { const o = getComputedStyle(p).overflowX; if (o === 'auto' || o === 'scroll' || o === 'hidden') { defile = true; break; } p = p.parentElement; }
    if (!defile) hors.push(nom(el) + ' (' + Math.round(r.left) + '→' + Math.round(r.right) + ')');
  }
  out.hors_ecran = hors.slice(0, 15);
  // texte qui sort de sa propre boîte (carte, cellule, bouton) sans défiler : coupé ou débordant
  const locaux = [];
  for (const el of document.querySelectorAll('body *')) {
    if (!vis(el)) continue; const cs = getComputedStyle(el); if (cs.display === 'inline' || el.closest('svg')) continue; if (/(auto|scroll)/.test(cs.overflowX)) continue; if (el.closest('.vh')) continue; { const tr = el.closest('tr'); if (tr && tr.getBoundingClientRect().width <= 1) continue; }
    if (el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0) locaux.push(nom(el) + ' (' + el.scrollWidth + ' > ' + el.clientWidth + ')');
  }
  out.debord_local = locaux.slice(0, 15); out.nb_debord_local = locaux.length;
  // cibles tactiles
  const cibles = [];
  for (const el of document.querySelectorAll('a[href],button,input:not([type=hidden]),select,textarea,summary,[role=button],[role=tab],[tabindex]:not([tabindex="-1"])')) {
    if (!vis(el)) continue;
    const r = el.getBoundingClientRect(); const cs = getComputedStyle(el);
    // case à cocher / radio : la zone cliquable est l'étiquette entière
    let boite = r;
    if (el.matches('input[type=checkbox],input[type=radio]')) { const l = el.closest('label') || (el.id && document.querySelector('label[for="' + el.id + '"]')); if (l) boite = l.getBoundingClientRect(); }
    if (boite.height >= 43.5 && boite.width >= 43.5) continue;
    // lien en ligne dans une phrase : exception WCAG 2.5.8, signalé à part
    const enLigne = el.tagName === 'A' && cs.display === 'inline' && el.closest('p,li,small,.hint,.sum,span,td,div') && (el.parentElement.textContent.trim().length > el.textContent.trim().length + 3);
    cibles.push({ el: nom(el), w: Math.round(boite.width), h: Math.round(boite.height), enLigne: !!enLigne });
  }
  out.cibles = cibles;
  // tableaux : en-têtes
  const tabs = [];
  for (const t of document.querySelectorAll('table')) {
    if (!vis(t) && !t.closest('[hidden]')) continue;
    const ths = [...t.querySelectorAll('th')];
    const csT = getComputedStyle(t);
    const entete = ths.filter((th) => th.closest('thead') || th.parentElement === t.rows[0]);
    const caches = entete.filter((th) => getComputedStyle(th).display === 'none' || getComputedStyle(th.parentElement).display === 'none');
    tabs.push({ t: nom(t).split(' «')[0], nbTh: ths.length, sansScope: ths.filter((th) => !th.getAttribute('scope') && !th.closest('thead')).length + ths.filter((th) => th.closest('thead') && !th.getAttribute('scope')).length,
      enteteMasque: caches.length, display: csT.display, role: t.getAttribute('role') || '', aCaption: !!t.querySelector('caption') || !!t.getAttribute('aria-label') || !!t.getAttribute('aria-labelledby'),
      cellulesSansEtiquette: csT.display === 'block' ? [...t.querySelectorAll('td')].filter((td) => !td.getAttribute('data-label') && !td.hasAttribute('colspan') && td.textContent.trim()).length : 0,
      dansDefilant: (() => { let p = t.parentElement; while (p && p !== document.body) { const o = getComputedStyle(p).overflowX; if (o === 'auto' || o === 'scroll') return true; p = p.parentElement; } return false; })() });
  }
  out.tableaux = tabs;
  // alignement des chiffres : cellule dont tout le texte est un nombre / montant
  const re = /^[−\-+]?\s*[\d’' ]+([.,]\d+)?\s*(%|CHF|h|j|jours)?$/;
  const nb = [];
  for (const td of document.querySelectorAll('td,th')) {
    if (!vis(td)) continue; const tx = td.textContent.trim(); if (!tx || tx.length > 18 || !/\d/.test(tx) || !re.test(tx)) continue;
    const cs = getComputedStyle(td); const dateLike = /^\d{1,2}[./]\d{1,2}[./]\d{2,4}$/.test(tx) || /^\d{4}$/.test(tx) || /^\d{4}-\d{2}-\d{2}$/.test(tx) || /^\d{4}$/.test(tx.replace(/\s/g, ''));
    if (dateLike) continue;
    // en mode carte (mobile) les valeurs sont alignées à droite par la mise en page de la carte
    nb.push({ el: nom(td), align: cs.textAlign, tnum: /tnum/.test(cs.fontFeatureSettings) || cs.fontVariantNumeric.includes('tabular') });
  }
  out.chiffres = { total: nb.length, mal_alignes: nb.filter((x) => !(x.align === 'right' || x.align === 'end')).slice(0, 12), sans_tnum: nb.filter((x) => !x.tnum).length };
  // contraste (WCAG 2.x) calculé ici, car axe-core ne sait pas lire le fond sous un pseudo-élément (halo du fond de page) : fond = couches d'arrière-plan des ancêtres composées de bas en haut
  const num = (c) => { const m = c.match(/-?[\d.]+/g); if (!m || m.length < 3) return null; let [r, g, b, a] = m.map(Number); if (/^color\(/.test(c)) { r *= 255; g *= 255; b *= 255; } return [r, g, b, m.length > 3 ? a : 1]; };
  const sur = (f, b) => [f[0] * f[3] + b[0] * (1 - f[3]), f[1] * f[3] + b[1] * (1 - f[3]), f[2] * f[3] + b[2] * (1 - f[3]), 1];
  const lum = ([r, g, b]) => { const k = (v) => { v /= 255; return v <= .03928 ? v / 12.92 : Math.pow((v + .055) / 1.055, 2.4); }; return .2126 * k(r) + .7152 * k(g) + .0722 * k(b); };
  const rapport = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + .05) / (Math.min(x, y) + .05); };
  const fondDe = (el) => { const couches = []; let p = el; while (p) { const cs = getComputedStyle(p); const bc = num(cs.backgroundColor); if (bc && bc[3] > 0) couches.push(bc);
      if (cs.backgroundImage && cs.backgroundImage !== 'none' && /gradient/.test(cs.backgroundImage)) { const cols = (cs.backgroundImage.match(/rgba?\([^)]*\)/g) || []).map(num).filter(Boolean); if (cols.length) { const mo = [0, 1, 2, 3].map((i) => cols.reduce((t, c) => t + c[i], 0) / cols.length); couches.push(mo); } }
      if (bc && bc[3] >= .999) break; p = p.parentElement; }
    let fond = [255, 255, 255, 1]; const rootBg = num(getComputedStyle(document.documentElement).backgroundColor); if (rootBg && rootBg[3] > 0) fond = rootBg; for (let i = couches.length - 1; i >= 0; i--) fond = sur(couches[i], fond); return fond; };
  const faibles = []; let testes = 0;
  for (const el of document.querySelectorAll('body *')) {
    if (!vis(el)) continue; if (!([...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()))) continue;
    if (el.closest('.vh,[hidden],script,style')) continue; const cs = getComputedStyle(el); if (el.matches(':disabled')) continue;
    let fg = num(cs.color); if (!fg) continue; let op = 1; for (let q = el; q; q = q.parentElement) op *= parseFloat(getComputedStyle(q).opacity); fg = [fg[0], fg[1], fg[2], fg[3] * op];
    const fond = fondDe(el); const eff = sur(fg, fond); const taille = parseFloat(cs.fontSize), gras = parseInt(cs.fontWeight, 10) >= 700; const grand = taille >= 24 || (taille >= 18.66 && gras);
    const seuil = grand ? 3 : 4.5; const rr = rapport(eff, fond); testes++;
    if (rr < seuil) faibles.push({ el: nom(el), ratio: Math.round(rr * 100) / 100, seuil, couleur: cs.color, fond: 'rgb(' + fond.slice(0, 3).map(Math.round).join(',') + ')' });
  }
  out.contraste = { testes, faibles: faibles.slice(0, 25), nb_faibles: faibles.length };
  // repères : h1 unique, main, langue, ordre des titres, champs sans étiquette (complément d'axe)
  out.reperes = { h1: document.querySelectorAll('h1').length, main: document.querySelectorAll('main').length, lang: de.lang, titre: document.title };
  return out;
}

(async () => {
  const b = await chromium.launch();
  const bilan = [];
  for (const [vnom, w, h] of VUES) {
    for (const theme of ['dark', 'light']) {
      const ctx = await b.newContext({ viewport: { width: w, height: h }, reducedMotion: 'reduce', bypassCSP: true });
      await ctx.addInitScript((t) => { try { localStorage.setItem('tb-theme', t); } catch (x) {} }, theme);
      const p = await ctx.newPage();
      await p.goto(e.BASE + '/login'); await p.fill('input[name=username]', e.USER_NAME); await p.fill('input[name=password]', e.PASS); await p.click('button'); await p.waitForLoadState();
      for (let [n, u, avant] of PAGES) {
        await p.goto(e.BASE + u); await p.waitForLoadState();
        if (avant === 'plan-apercu') { await p.setInputFiles('#fichierPlan', e.WORK + '/abacus.csv'); await p.click('form[action$="/plan/apercu"] button'); await p.waitForLoadState(); }
        if (avant === 'et-si-achat') { await p.locator('#fiche-achat summary').click(); await p.fill('#achat_prix', '3000'); await p.fill('#achat_mise_en_service', '2026-12-01'); await p.selectOption('#achat_categorie', 'amortissement.informatique');
          await p.click('#calc-achat'); await p.waitForLoadState(); if (!(await p.locator('#calc-achat').count())) throw new Error('et-si achat : formulaire absent après calcul'); avant = 'ouvrir-details'; }
        if (avant === 'ouvrir-details') { await p.evaluate(() => document.querySelectorAll('main details').forEach((d) => (d.open = true))); }
        await p.addScriptTag({ content: AXE });
        const axe = await p.evaluate(async () => { const r = await axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'] } });
          const f = (v, inc) => ({ id: v.id, impact: inc ? 'incomplet' : v.impact, aide: v.help, nb: v.nodes.length, ex: v.nodes.slice(0, 4).map((x) => ({ cible: x.target.join(' '), msg: (x.any[0] || x.all[0] || x.none[0] || {}).message || '' })) });
          return r.violations.map((v) => f(v, false)).concat(r.incomplete.filter((v) => v.id === 'color-contrast').map((v) => f(v, true))); });
        const m = await p.evaluate(mesures, w);
        // arbre d'accessibilité (ce que lit un lecteur d'écran) : tableaux, en-têtes de colonne, cellules
        const cdp = await ctx.newCDPSession(p); await cdp.send('Accessibility.enable');
        const { nodes } = await cdp.send('Accessibility.getFullAXTree'); const roles = {};
        for (const nd of nodes) { if (nd.ignored) continue; const r = nd.role && nd.role.value; roles[r] = (roles[r] || 0) + 1; }
        m.ax_roles = { table: roles.table || 0, row: roles.row || 0, columnheader: roles.columnheader || 0, rowheader: roles.rowheader || 0, cell: roles.cell || 0, link: roles.link || 0, button: roles.button || 0 };
        m.dom_tables = await p.evaluate(() => [...document.querySelectorAll('table')].filter((t) => t.getBoundingClientRect().height > 0).length);
        m.dom_th = await p.evaluate(() => [...document.querySelectorAll('table th')].filter((t) => t.closest('table').getBoundingClientRect().height > 0).length);
        await cdp.detach();
        // les raccourcis d'écran clair/sombre : le thème réellement appliqué
        m.theme = await p.evaluate(() => document.documentElement.getAttribute('data-theme'));
        const rec = { page: n, vue: vnom, theme, axe, ...m };
        bilan.push(rec);
        if (theme === 'dark' || e.TOUTES_CAPTURES === '1') await p.screenshot({ path: `${e.OUT}/${vnom}-${theme}-${n}.png`, fullPage: true });
      }
      await ctx.close();
    }
  }
  await b.close();
  fs.writeFileSync(e.OUT + '/audit.json', JSON.stringify(bilan, null, 1));
})().catch((x) => { console.error(x.stack || x.message); process.exit(1); });
