# Site News Informatique — récap hardware automatique + application (PWA)

Site statique + application web progressive (PWA) présentant les actualités hardware,
**entièrement régénéré par un robot GitHub Actions** (aucune IA, aucun PC allumé requis).

- 🌐 **Site en ligne (gratuit, GitHub Pages)** : https://bredouan06400-jpg.github.io/news-informatique/
- 📦 **Dépôt** : https://github.com/bredouan06400-jpg/news-informatique
- 📱 **Application iOS/Android** : le même site, installable (PWA) — QR code dans la
  section « Application mobile » (`assets/qr/qr-app.png`).
- 🔔 **Alertes** : `data/latest.json` sert de signal ; l'app affiche le bouton
  « 🆕 Nouveautés » + une notification quand le robot publie du nouveau contenu.

## Ce que contient la page (tout est automatique)

| Bloc | Contenu |
|---|---|
| En-tête | Semaine ISO en cours (« Semaine 49 — du lundi … au dimanche … ») |
| 🔴 À la une | Les 3 news les plus marquantes des 7 derniers jours, avec image |
| Catégories | GPU, CPU, Stockage & Mémoire, Périphériques & Écrans, Logiciels/Drivers/Sécurité, Entreprises & Marché — 8 news max chacune, image de la news principale |
| 🟡 Rumeurs | News détectées comme rumeurs/fuites (badge jaune) |
| 🎬 Vidéos | 4 vidéos de moins de 10 jours de chaînes hardware, lecteur chargé au clic |
| 📚 Le mois en news | Les 4 semaines précédentes, repliables (≈ 1 mois d'historique) |

## Structure

Emplacement du projet : `F:\IA\Projet info IA\Projet site web AI claude\`

```
Projet site web AI claude/          (= dépôt Git → GitHub Pages)
├── index.html             ← page GÉNÉRÉE par le robot (ne pas éditer à la main)
├── scripts/
│   ├── template.html      ← gabarit de la page (mise en forme, CSS, sections fixes)
│   └── update_news.py     ← le robot (bibliothèque standard Python uniquement)
├── data/
│   ├── news.json          ← base des news du dernier mois + vidéos récentes
│   └── latest.json        ← signal d'alerte lu par l'application
├── manifest.webmanifest   ← manifeste PWA
├── sw.js                  ← service worker (hors-ligne) ; VERSION réécrite par le robot
├── assets/js/app.js       ← installation PWA, alertes, lecteur vidéo au clic
├── assets/img/            ← icônes + images de secours par catégorie
└── .github/workflows/update-news.yml  ← planification du robot
```

## Le robot (`scripts/update_news.py`)

Planification : **tous les 3 jours à 7h UTC** + **chaque lundi à 5h UTC** (bascule de
semaine dès le matin). Lancement manuel : onglet **Actions** → « MAJ automatique des
news » → **Run workflow**.

À chaque passage :
1. Lit les flux RSS (Cowcotland, Hardware & Co, Tom's Hardware FR/EN, Les Numériques,
   Clubic, 01net, Frandroid, TechPowerUp, Phoronix, The Verge) et les flux YouTube
   (Hardware Unboxed, Gamers Nexus, Linus Tech Tips, JayzTwoCents, Digital Foundry).
2. Classe chaque news par catégorie (mots-clés), détecte les rumeurs, écarte les bons
   plans / promos, les tutoriels et le hors-sujet (smartphones, consoles, TV…).
3. Classe « À la une » par un score : catégorie, mots forts (lancement, annonce, faille,
   prix…), **recoupement par plusieurs sources**, fraîcheur, source francophone.
4. Fusionne avec `data/news.json`, supprime ce qui a plus de 4 semaines + la semaine en cours.
   **Traduit automatiquement en français** les titres/résumés anglais et les titres de
   vidéos (service gratuit Google Traduction, sans clé) — une seule fois par news, le
   texte original est conservé (`orig_title`) et visible au survol du repère « EN→FR ».
   Si le service ne répond pas, l'original s'affiche avec « EN » et sera retraduit au
   passage suivant. Le classement se fait toujours sur le texte original.
5. Régénère `index.html` depuis `scripts/template.html`, met à jour `latest.json` et `sw.js`.
6. Ne publie rien s'il n'y a ni nouvelle news, ni nouvelle vidéo, ni changement de semaine.

Options locales : `--force` (régénère sans nouveauté), `--offline` (sans réseau, depuis
`news.json` — utile pour tester une modification du gabarit).

## Tester en local

```powershell
py -3.12 scripts\update_news.py
```

```powershell
py -3.12 -m http.server 8787
```

Puis ouvrir http://localhost:8787.

## Modifier le site

- **Mise en forme / textes fixes** : éditer `scripts/template.html`, puis lancer
  `py -3.12 scripts\update_news.py --offline --force`.
- **Sources, catégories, mots-clés, exclusions** : listes en tête de `update_news.py`.

## Notes

- Les images et vidéos sont affichées depuis les sites d'origine (pas de copie) et
  renvoient vers l'article ou la vidéo ; si une image ne charge plus, une image de
  secours de la catégorie la remplace.
- Hardware & Co : flux momentanément inaccessible (certificat HTTPS expiré côté site) ;
  le robot le réessaie à chaque passage. VideoCardz bloque les robots (403).
