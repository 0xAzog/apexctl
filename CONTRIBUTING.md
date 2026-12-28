# Contribuer

## Signaler un problème

Ouvre une « issue » avec :

- la sortie de `apexctl status` ;
- le rapport de `apexctl test` (`~/apexctl-rapport.txt`), ou de `apexctl test --ecran` pour l'écran ;
- ce que tu attendais et ce que tu as vu.

Relis le rapport avant de le publier : il contient les noms de tes configurations internes. Celui de l'écran contient aussi
le nom de ton profil, le chemin de ton dossier personnel et la fin du journal du service.

## Modifier le code

```bash
sudo pacman -S --needed python-pillow pyside6 python-pytest ttf-dejavu
python -m pytest
PYTHONPATH=. python -m apexctl demo    # fenêtre avec un clavier simulé
```

## Règles pour le protocole

- **N'envoie jamais de commandes au hasard à un clavier.** Certaines effacent la mémoire ou le font redémarrer en mode
  de secours.
- Une nouvelle trame doit avoir une source : une capture, une documentation ou un projet qui l'a essayée.
- L'écriture en mémoire flash passe seulement par `Keyboard.write_slot`, sur demande, après une sauvegarde.
- Un nouveau modèle s'ajoute dans `MODELS` (`protocol.py`) avec `flash=False` jusqu'à un essai réel.
- Pas de logo, d'image ni de fichier de SteelSeries dans le dépôt.
