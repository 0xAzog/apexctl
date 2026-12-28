# Historique

## 1.6.2
- Écran OLED : « Inverser le noir et le blanc » ne donne plus un écran tout blanc avec le texte, l'horloge, le système et la musique.
- L'image est renvoyée chaque seconde, au cas où le clavier réaffiche son propre écran.
- `apexctl test --ecran` : contrôle pas à pas de l'écran.
- `apexctl oled` prévient quand rien n'a été envoyé.

## 1.6.1
- Changer un réglage met fin à la pause après l'activation d'une configuration interne.
- La fenêtre défile quand elle est trop petite (gestionnaires en mosaïque).

## 1.6.0
- Gen 3 : écriture des configurations internes, débloquée par `apexctl memoire`.

## 1.5.0
- Page Applis : visualiseur audio, images et GIF sur les touches, musique, notifications, CS2 et Dota 2.

## 1.4.0
- Éditeur d'éclairage : dégradés jusqu'à 8 couleurs, direction, taille, ambiances, effet Reflet.

## 1.3.0
- Aperçu instantané de l'actuation et switch animé par la pression réelle.

## 1.2.0 à 1.2.2
- Prise en charge de l'Apex Pro TKL Gen 3 (`1038:1642`), anciens firmwares 1.17 en lecture seule.

## 1.1.0
- Clavier 3D en arrière-plan, page d'accueil, daemon lancé à l'ouverture de session.

## 1.0.0
- Première version complète : éclairage, actuation, réaffectation, macros, écran OLED, configurations internes, GameSense.
