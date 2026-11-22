# Time Billing 9.2-rc49 — en clair (préparée, pas encore en ligne)

- **Ce qui change pour vous** : les écrans principaux (tableau de bord, saisie, mandats, factures, paramètres) vont environ deux fois plus vite ; rien d'autre ne change à l'écran.
- **Rien ne change dans vos chiffres ni dans vos pages** : les écrans principaux sont identiques à ceux d'avant (comparés page par page, mêmes textes, mêmes chiffres) et les PDF de factures sont identiques à l'octet.
- **Installé mais éteint** : le lot « clôture d'affaires, paiements, relances, messages confirmables » est dans l'application mais débranché. Aucun nouvel écran, aucune nouvelle fenêtre tant qu'on ne l'allume pas, ce qui est une étape à part, avec votre accord (décisions à prendre : `docs/RC49-NOTES.md`, partie A ; aucune n'est nécessaire pour mettre rc49 en ligne).
- **Confidentialité** : un test vérifie que mots de passe, jetons, IBAN et adresses n'apparaissent jamais dans les journaux ; aucune fuite trouvée.
- **Base de données** : au premier démarrage, l'application ajoute des « tiroirs » vides (2 tableaux vides, 4 colonnes vides sur les mandats, 3 « index » pour retrouver vite) ; aucune de vos données n'est touchée ni déplacée.
- **Ce qui est vérifié** : les 1391 tests passent ; la mise à jour a été répétée sur une base fictive (48 contrôles, aucun échec), y compris le retour à l'ancienne version.
- **Pas encore vérifié** : la vraie base (contrôle sur copie par le superviseur avant la mise en ligne, comme pour rc48) et le fichier de service du serveur (qui doit transmettre les deux réglages du lot : à contrôler à la mise en ligne).
- **Votre rôle** : donner le GO. Rien à faire de votre côté, rc49 s'installe comme rc48.
- **Retour arrière** : possible sans perte : on restaure la sauvegarde faite juste avant la mise en ligne (voie sûre) ; les tiroirs vides peuvent rester, ils ne gênent pas. Une sauvegarde « JSON » faite après la mise en ligne n'est pas relisible telle quelle par l'ancienne version (détail et contournement dans `docs/RC49-NOTES.md`).
