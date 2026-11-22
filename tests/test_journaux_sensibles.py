"""BILL-JOURNAUX : aucune donnée sensible dans les journaux de l'application. Données synthétiques seulement (base jetable).

Run:  /root/venvs/rc25-test-venv/bin/python -I outils/run_tests_isolated.py tests.test_journaux_sensibles

Les parcours principaux sont joués (connexion ratée et réussie, blocage par trop d'essais, changement de mot de passe, facture, avoir, sauvegarde, restauration,
import de feuilles de temps, erreurs internes) pendant que l'on capte : le logger (tous niveaux, tracebacks compris), stdout, stderr. Le test échoue si l'un de
ces textes y apparaît : mots de passe, hachage, clé de session, identifiant de session serveur, jeton d'abonnement, IBAN complet, adresses complètes, montants.
Le journal d'audit (table `audit`, ajout seul) est contrôlé aussi, sauf pour les montants : la trace comptable des avoirs et des factures les garde par décision
(ils sont nécessaires à l'audit), mais jamais le détail d'une adresse, un IBAN ni un secret.
"""
import contextlib, hashlib, io, logging, os, re, sqlite3, unittest
from datetime import datetime, time

import app.app as m
from tests.test_bmdp1_mot_de_passe import Pw, OLD, NEW, URL
from tests.test_import import FAKE_ISSUER, workbook

BAD_IBAN = 'CH12 3456 7890 1234 5678 9'                           # IBAN fictif invalide saisi par erreur : jamais au journal
BAD_QRIBAN = 'CH44 3199 9123 0008 8901 3'
WRONG_USER = 'Identifiant-erreur-fictif-777'                   # un mot de passe tapé par erreur dans le champ « identifiant »
WRONG = 'Tentative-erronee-fictive-4242'
CAL_LINE_ADDR = ('Rue de Test 2', 'Rue Imaginaire 1', 'Chemin des Fictifs 77', '1204 Nulle-Part')          # adresse de l'émetteur / du client (synthétiques)


class Capture:
    """Logger racine + logger de l'application + stdout + stderr, au format complet (message + traceback)."""
    def __init__(self):
        self.lines, self.out, self.err = [], io.StringIO(), io.StringIO()
        fmt = logging.Formatter('%(name)s %(levelname)s %(message)s')

        class H(logging.Handler):
            def emit(h, rec): self.lines.append(fmt.format(rec))
        self.h = H(); self.root = logging.getLogger(); self.stack = contextlib.ExitStack()

    def __enter__(self):
        self.old = self.root.level; self.root.setLevel(logging.DEBUG); self.root.addHandler(self.h); m.APP.logger.addHandler(self.h)
        self.stack.enter_context(contextlib.redirect_stdout(self.out)); self.stack.enter_context(contextlib.redirect_stderr(self.err))
        return self

    def __exit__(self, *a):
        self.stack.close(); self.root.removeHandler(self.h); m.APP.logger.removeHandler(self.h); self.root.setLevel(self.old)

    def text(self): return '\n'.join(self.lines) + self.out.getvalue() + self.err.getvalue()


class Journaux(Pw):
    def secrets(self, extra=()):
        """Textes qui ne doivent jamais figurer dans un journal (et leurs variantes d'écriture)."""
        iban = FAKE_ISSUER['iban']
        s = {'mot de passe actuel': OLD, 'nouveau mot de passe': NEW, 'mot de passe erroné': WRONG, 'identifiant erroné': WRONG_USER,
             'clé SECRET_KEY': os.environ.get('SECRET_KEY') or '\0', 'IBAN avec espaces': iban, 'IBAN compact': iban.replace(' ', ''),
             'jeton de redémarrage': '\0', 'IBAN erroné': BAD_IBAN, 'IBAN erroné compact': BAD_IBAN.replace(' ', ''), 'QR-IBAN': BAD_QRIBAN}
        for a in CAL_LINE_ADDR: s['adresse : ' + a] = a
        for i, e in enumerate(extra): s[f'secret {i}'] = e
        return {k: v for k, v in s.items() if v and v != '\0'}

    def amounts(self):
        """Montants du client (HT, TTC, tarif) de la facture et de l'avoir de ce test, en plusieurs écritures."""
        out = set()
        for q in ('SELECT * FROM invoices', 'SELECT * FROM credit_notes'):
            for r in self.sql(q):
                for k in r.keys():
                    if any(w in k for w in ('amount', 'total', 'ttc', 'rate', 'ht')) and isinstance(r[k], (int, float)) and r[k] >= 100:
                        v = float(r[k]); out |= {f'{v:.2f}', f"{v:,.2f}".replace(',', "'"), f"{v:,.2f}".replace(',', ' ').replace('.', ','), f"{v:.2f}".replace('.', ',')}
        return {a for a in out if len(a) >= 6}

    def session_secrets(self):
        sids = [r[0] for r in self.sql('SELECT sid FROM web_sessions')]
        cookies = [c.value for c in getattr(self.c._cookies if hasattr(self.c, '_cookies') else {}, 'values', lambda: [])()] if False else []
        try:
            for ck in self.c._cookies.values(): cookies.append(ck.value)
        except Exception: pass
        try: cookies += [c.value for c in self.c.cookie_jar]
        except Exception: pass
        return sids + [c for c in cookies if len(c) > 20]

    def audit_text(self): return '\n'.join(f'{r["event"]} {r["detail"]}' for r in self.sql('SELECT event, detail FROM audit'))

    def attempt(self, pw, ip='198.51.100.9'): return self.login(pw, ip)

    def journey(self):
        """Tous les parcours, avec des erreurs. Retourne (capture, jeton de restauration d'essai)."""
        with Capture() as cap:
            # connexion ratée (plusieurs fois, jusqu'au blocage) puis réussie
            for _ in range(7): self.attempt(WRONG, '203.0.113.50')
            m.APP.test_client().post('/login', data={'username': WRONG_USER, 'password': WRONG}, environ_base={'REMOTE_ADDR': '203.0.113.51'})
            self.assertEqual(self.attempt(OLD)[1].status_code, 302)
            # changement de mot de passe : refus puis succès
            self.change(current=WRONG); self.change(new='court'); self.change(confirm='autre-chose-entierement')
            self.assertEqual(self.change().status_code, 302)
            # adresses de facturation : ajout, modification, doublon refusé (adresse complète fictive : jamais au journal, seul le libellé y va)
            ADR = 'Client Fictif SA\nChemin des Fictifs 77\n1204 Nulle-Part'
            with m.db() as cx: ck = m.address_groups(cx)[0]['key']
            self.c.post('/adresses/ajouter', data={'client_key': ck, 'label': 'siège fictif', 'contact': '', 'address': ADR})
            self.c.post('/adresses/ajouter', data={'client_key': ck, 'label': 'siège fictif', 'contact': '', 'address': ADR})
            aid = self.scalar("SELECT MAX(id) FROM billing_addresses")
            self.c.post(f'/adresses/{aid}', data={'label': 'siège fictif', 'contact': '', 'address': ADR + '\nBâtiment B'})
            self.c.post(f'/adresses/{aid}', data={'act': 'desactiver'})
            # abonnement de calendrier : jeton jamais journalisé
            r = self.c.post('/calendrier/abonnement'); self.cal_link = re.search(r'/calendrier/abonnement/([A-Za-z0-9_-]{20,})', r.get_data(as_text=True))
            # facture + avoir (émis) + une note de crédit refusée
            self.c.get(f'/invoice/{self.iid}.pdf')
            self.issued_cn(amount='100', treatment='remboursement')
            self.credit(amount='999999', treatment='remboursement')                                  # refus (montant au-delà de la facture)
            self.c.get('/credit/9999'); self.c.get('/invoice/9999.pdf')   # introuvable
            # sauvegarde + restauration (acceptée, puis fichiers refusés)
            backup = self.c.get('/backup').data
            tok = self.c.post('/restore', data={'backup': (io.BytesIO(backup), 'sauvegarde.json')}, content_type='multipart/form-data').headers['Location'].rsplit('/', 1)[-1]
            self.c.post(f'/restore/{tok}', data={'action': 'restore', 'confirm': 'RESTAURER'})
            self.c.post('/restore', data={'backup': (io.BytesIO(b'{pas du json'), 'mauvais.json')}, content_type='multipart/form-data')
            self.c.post('/restore', data={'backup': (io.BytesIO(backup[:len(backup) // 2]), 'coupe.json')}, content_type='multipart/form-data')
            tok2 = self.c.post('/restore', data={'backup': (io.BytesIO(backup), 'sauvegarde.json')}, content_type='multipart/form-data').headers['Location'].rsplit('/', 1)[-1]
            self.c.post(f'/restore/{tok2}', data={'action': 'restore', 'confirm': 'non'})                      # confirmation manquante
            real = m.restore_service.rebuild
            def boom(*a, **k): raise RuntimeError('panne de reconstruction fictive')
            m.restore_service.rebuild = boom
            try: self.c.post(f'/restore/{tok2}', data={'action': 'restore', 'confirm': 'RESTAURER'})        # erreur inattendue
            finally: m.restore_service.rebuild = real
            self.c.post(f'/restore/{tok2}', data={'action': 'cancel'})
            # import de feuilles de temps (UBS) : classeur illisible, puis accepté
            self.c.post('/import', data={'workbook': (io.BytesIO(b'pas un classeur'), 'x.xlsx')}, content_type='multipart/form-data')
            wb = workbook({'MAR': [(datetime(2025, 3, 3), 'a', 'Alpha', time(8, 0), time(9, 0), 1)], 'AVR': [(datetime(2025, 4, 1), 'b', 'Beta', None, None, 0.5)]})
            t = self.c.post('/import', data={'workbook': (io.BytesIO(wb), 'Time sheet test.xlsx')}, content_type='multipart/form-data').headers['Location'].rsplit('/', 1)[-1]
            names = m.load_stage(t)['project_names']
            form = {f'map_{i}': str({'Alpha': self.p1, 'Beta': self.p2}[n]) for i, n in enumerate(names)}; form['action'] = 'save'
            self.c.post(f'/import/review/{t}', data=form)
            fp = re.search(r'name="fingerprint" value="([0-9a-f]+)"', self.c.get(f'/import/review/{t}').get_data(as_text=True)).group(1)
            self.c.post(f'/import/review/{t}', data=dict(form, action='commit', fingerprint=fp, ack='1'))
            # erreur interne (500) : jamais le détail au navigateur, le détail au journal
            real_t = m.render_template
            def boom_t(*a, **k): raise RuntimeError('panne d\'affichage fictive')
            m.render_template = boom_t
            try: self.c.get(f'/credit/{self.scalar("SELECT MAX(id) FROM credit_notes")}')
            finally: m.render_template = real_t
            # paramètres de l'émetteur : IBAN et QR-IBAN invalides (refus / avertissement), puis retour aux valeurs fictives
            self.c.post('/settings', data=dict(FAKE_ISSUER, iban=BAD_IBAN))
            self.c.post('/settings', data=dict(FAKE_ISSUER, qr_iban=BAD_QRIBAN, issuer_street='Rue', issuer_house_num='1', issuer_pcode='1200', issuer_city='Genève', issuer_country='CH'))
            self.c.post('/settings', data=FAKE_ISSUER)
            self.c.post('/logout')
        return cap

    def test_aucune_donnee_sensible_dans_les_journaux(self):
        cap = self.journey()
        seen = cap.text()
        if os.environ.get('JOURNAUX_VOIR'): print('=====JOURNAL=====\n' + seen + '\n=====AUDIT=====\n' + self.audit_text(), file=__import__('sys').__stderr__)   # relecture à la main (synthétique)
        self.assertTrue(cap.lines, 'le parcours doit au moins produire des lignes de journal (erreurs internes, refus)')
        cle = {k: v for k, v in self.secrets().items()}
        h = self.stored()[0]['pw_hash']; cle['hachage scrypt'] = h; cle['hachage (corps)'] = h.split('$')[-1]
        for sid in self.session_secrets(): cle['session ' + sid[:6]] = sid
        if self.cal_link: cle['jeton d\'abonnement'] = self.cal_link.group(1)
        for k, v in cle.items():
            self.assertNotIn(v, seen, 'dans les journaux du logger/stdout/stderr : ' + k)
            self.assertNotIn(v, self.audit_text(), 'dans le journal d\'audit : ' + k)
        for a in self.amounts(): self.assertNotIn(a, seen, 'montant client dans les journaux : ' + a)
        # le journal d'audit des connexions : une ligne par événement, sans mot de passe
        ev = [r[0] for r in self.sql('SELECT event FROM audit')]
        for e in ('login_failed', 'login_ok', 'login_throttled', 'password_changed', 'password_change_failed', 'credit_note_issued', 'json_restored', 'json_backup_exported', 'billing_address_added', 'billing_address_updated', 'billing_address_desactiver'):
            self.assertIn(e, ev, e)

    def test_les_erreurs_internes_restent_au_journal_sans_secret(self):
        with Capture() as cap:
            real_t = m.render_template
            m.render_template = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('panne fictive'))
            try: r = self.c.get('/')
            finally: m.render_template = real_t
        self.assertEqual(r.status_code, 500)
        body = r.get_data(as_text=True)
        self.assertNotIn('panne fictive', body); self.assertNotIn('Traceback', body)
        self.assertIn('panne fictive', cap.text())                      # le détail technique est bien au journal du service
        for k, v in self.secrets().items(): self.assertNotIn(v, cap.text(), k)

    def test_le_test_detecte_une_fuite(self):
        """Garde-fou : si un secret était journalisé, la capture le verrait."""
        with Capture() as cap:
            m.APP.logger.warning('fuite simulée %s', WRONG); print(FAKE_ISSUER['iban'])
        for v in (WRONG, FAKE_ISSUER['iban']): self.assertIn(v, cap.text())

    def test_une_fuite_dans_un_parcours_serait_vue(self):
        """Mutation : si la connexion journalisait le mot de passe tapé, le parcours complet le ferait apparaître dans la capture."""
        real = m.security.credentials_ok
        def leaky(sec, user, pw, c):
            m.APP.logger.warning('connexion refusée pour %s / %s', user, pw); return real(sec, user, pw, c)
        m.security.credentials_ok = leaky
        try: cap = self.journey()
        finally: m.security.credentials_ok = real
        for v in (WRONG, WRONG_USER): self.assertIn(v, cap.text())


if __name__ == '__main__': unittest.main()
