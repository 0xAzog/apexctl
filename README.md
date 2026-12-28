# apexctl, by Azog

Réglages des **SteelSeries Apex Pro TKL filaires** sous Linux, sans SteelSeries GG : modèle 2023 (`1038:1628`) et
**Gen 3** (`1038:1642`).

![Page d'accueil d'apexctl](docs/accueil.png)

*In English: an unofficial Linux app for the wired SteelSeries Apex Pro TKL (2023 and Gen 3): RGB, actuation, rapid
trigger, remapping, macros, OLED screen and on-board configs. The interface is in French for now.*

> Projet indépendant, sans lien avec SteelSeries. Le protocole du clavier n'est pas documenté : utilise apexctl à tes
> risques. Il ne touche jamais au firmware.

| Éclairage                        | Actuation                        | Écran OLED                    |
| -------------------------------- | -------------------------------- | ----------------------------- |
| ![Éclairage](docs/eclairage.png) | ![Actuation](docs/actuation.png) | ![Écran OLED](docs/ecran.png) |

## Installer (Arch)

Dans le dossier du projet :

```bash
makepkg -si
```

Le daemon s'active tout seul : c'est un service systemd utilisateur, lancé à chaque ouverture de session. Rien n'est
ajouté au noyau. Si le clavier n'est pas détecté, débranche-le puis rebranche-le. Contrôle ensuite tout sur ton matériel :

```bash
apexctl test      # questions + rapport dans ~/apexctl-rapport.txt
apexctl test --ecran   # si l'écran du clavier n'affiche rien
apexctl           # la fenêtre
apexctl demo      # la fenêtre avec un clavier simulé
```

`apexctl test` n'écrit rien en mémoire flash et remet les touches comme avant.

Sur la Gen 3, « Enregistrer ici » (configurations internes) reste bloqué jusqu'à la réussite de `apexctl memoire` : cet essai
sauvegarde les 5 configurations, écrit dans la cinquième, relit, puis la remet comme avant. Il vaut pour un firmware donné.

## Face à SteelSeries GG

| SteelSeries GG | apexctl |
|---|---|
| Key Bindings | Touches : clavier, multimédia, souris, macros |
| Meta Bindings | Touches, ligne « Fn + touche » |
| Dual Binding | Touches, ligne « Appui profond » |
| Actuation, Rapid Trigger, Protection, Rapid Tap | Actuation, avec préréglages, aperçu instantané et switch animé par la pression réelle |
| Macros, lancement de programmes | Macros |
| Prism : couches active, réactive et veille, dégradés, direction, taille, préréglages, écran en veille | Éclairage |
| Audio Visualizer | Éclairage, effet « Visualiseur audio » (paquet `libpulse`) |
| OLED : image, système, musique | Écran OLED, avec horloge, texte et alternance |
| 5 configurations internes | Clavier : lire, activer, enregistrer, restaurer |
| Configuration par jeu | Jeux |
| ImageSync, NowPlaying, Tidal, Discord, CS2, Dota 2 | Applis (Discord passe par les notifications du bureau) |
| GameSense | Jeux : éclairage par zones et texte à l'écran |

**Absents** : mise à jour du firmware (à faire sous Windows), calibration (menu OLED du clavier), PrismSync vers d'autres
appareils et capture d'écran en lumière, League of Legends, Moments, Sonar. L'éclairage ne peut pas être enregistré dans le clavier : son
format interne n'est pas connu. Versions Wireless non gérées.

## Fiabilité

Le protocole n'est pas documenté. Il vient des captures de
[steelseriesgg-rs](https://github.com/Ven0m0/steelseriesgg-rs) et
[apex-analog-mapper](https://github.com/lavindeep/apex-analog-mapper), faites sur ce modèle en firmware 1.19.7.

| Fonction | Commande | Vue sur un vrai 1628 (sous Windows) |
|---|---|---|
| Éclairage, écran | `40` `41` `1F` | oui |
| Actuation, sensibilité Rapid Trigger | `38 61` `38 65` | oui |
| Pression | `F3 50` | oui |
| Touche vers une autre touche, relecture | `36` `B6` | oui |
| Lire, écrire, activer une configuration interne | `83` `02 03 B1` `B2` | oui, écriture vérifiée sur la 5e |
| Relâchement, Rapid Tap marche/arrêt | `38 62` `38 66` | trames identiques à celles de GG |
| Paires Rapid Tap | `38 67` | forme observée, effet non vérifié |
| Fn + touche, appui profond, souris, multimédia | `36` couches 1 et 2 | non vérifié |

### Gen 3 (`1038:1642`)

| Fonction | Vue sur un vrai 1642 |
|---|---|
| Éclairage | oui, sous Linux |
| Actuation, avec sa propre table de 40 crans | oui, sous Linux |
| Écran, retour à l'affichage d'origine | oui, sous Linux, firmware 1.19.7, avec apexctl |
| Pression, réaffectation d'une touche, relecture, noms des configurations internes | oui, sous Linux, firmwares 1.17.7 et 1.19.7, avec apexctl |
| Écriture d'une configuration interne, relue octet par octet | oui, sous Linux, firmware 1.19.7, avec `apexctl memoire` |
| Rapid Trigger, Rapid Tap, Fn + touche, appui profond, macros | pas encore confirmé : mêmes commandes dans le firmware |

Sources en plus : [apex-pro-tkl-gen3-linux](https://github.com/SilasDaSilva/apex-pro-tkl-gen3-linux).

Après chaque réaffectation, apexctl relit le clavier et t'avertit s'il n'a pas gardé ce qui a été envoyé.

Une écriture dans une configuration interne n'a lieu que si tu la demandes : l'ancienne est d'abord copiée dans
`~/.config/apexctl/sauvegardes`, puis la nouvelle est relue octet par octet. Ne débranche pas le clavier pendant ce temps.

## Vie privée et sécurité

- Lire la pression permet de deviner la frappe. La règle udev ouvre cette interface aux programmes de ta session, comme
  l'exige tout logiciel de ce type. apexctl ne la lit que si une fonction en a besoin et n'enregistre rien.
- **Macros** : elles demandent en plus de lire la frappe de ce clavier (`evdev`) et de créer un clavier virtuel (`uinput`).
  C'est fermé par défaut. `sudo /usr/lib/apexctl/macros-access enable` l'ouvre, `disable` le referme.
- **GameSense** n'écoute que sur `127.0.0.1:27301`, refuse les pages web, et est désactivé par défaut.
- **Notifications** : apexctl lit le nom de l'application et le titre, pas le corps du message, et ne garde rien. Désactivé par défaut.
- **CS2 et Dota 2** passent par « Game State Integration », la fonction officielle de Valve : le jeu envoie ses infos, apexctl ne
  lit pas sa mémoire. Un jeton secret empêche un autre programme de se faire passer pour le jeu.
- Un profil importé peut contenir des commandes : la fenêtre les montre avant d'accepter.

## Ligne de commande

```bash
apexctl status
apexctl rgb static --color '#4f8cff' --brightness 60
apexctl actuation 1.2 [--dry-run]
apexctl oled rotate
apexctl profile Jeu
apexctl gamesense
systemctl --user status apexctl          # le daemon
systemctl --user mask --now apexctl      # ne plus le lancer (unmask pour revenir)
```

Avant l'ouverture de session (écran de connexion), le clavier utilise sa configuration interne : enregistre-y tes
réglages dans la page Clavier.

Le clavier 3D demande OpenGL 3.3. Il se coupe dans la page Clavier et disparaît tout seul si la carte ne suit pas.

## Dépannage

- **Accès refusé** : rebranche le clavier après l'installation.
- **Non détecté** : `lsusb | grep 1038` doit afficher `1038:1628` ou `1038:1642`.
- **Couleurs qui clignotent** : un autre logiciel pilote le clavier (OpenRGB par exemple).
- **Une touche réaffectée le reste après désinstallation** : utilise « Tout rétablir » avant, ou change de configuration avec Fn.
- **Un programme lancé par macro ne s'ouvre pas** avec le service : `systemctl --user import-environment DISPLAY WAYLAND_DISPLAY`.
- **Journal** : `journalctl --user -u apexctl`.

Désinstaller : `sudo pacman -R apexctl`.

## Développer

`python -m pytest` : `sim.py` interprète les octets comme le firmware. `protocol.py` construit les trames, `device.py` les
échange, `engine.py` synchronise, `onboard.py` décrit les configurations internes, `gui.py`, `widgets.py` et `scene.py` (3D) font la fenêtre.

Voir aussi [CONTRIBUTING.md](CONTRIBUTING.md) et [CHANGELOG.md](CHANGELOG.md).

## Licence

MIT, voir [LICENSE](LICENSE). SteelSeries, Apex Pro et les autres marques appartiennent à leurs propriétaires.
