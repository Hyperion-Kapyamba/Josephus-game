#!/usr/bin/env python3
"""Josephus : le cercle de la survie (version pygame, 60 FPS).

Commandes
  Clic gauche        choisir ta place dans le cercle
  Espace / Entrée    lancer (ou rejouer)
  Haut / Bas         nombre de personnes
  Gauche / Droite    pas K (une personne sur K est éliminée)
  + / -              vitesse de l'animation
  H                  indice (révèle la place sûre, ne compte pas au score)
  R                  nouvelle partie        M  son on/off        Échap  quitter

Dépendance : pygame   (sudo dnf install python3-pygame)
"""
import array
import colorsys
import math
import random
import sys

import pygame

try:
    from pygame import gfxdraw
except ImportError:  # très ancienne version de pygame
    gfxdraw = None

# --- Constantes --------------------------------------------------------------
L, H = 1000, 720
CX, CY, RAYON = 360, 360, 280
PANEL_X = 720
FPS = 60
DUREE_MORT = 0.45

BG_HAUT, BG_BAS = (12, 12, 26), (34, 16, 48)
FG, OR, ROUGE, GRIS, BLEU = (232, 232, 240), (255, 210, 74), (255, 77, 94), (74, 74, 98), (90, 209, 255)
DISCRET = (150, 150, 182)
CONFETTIS = [OR, ROUGE, BLEU, (157, 255, 122), (255, 139, 209), (255, 255, 255)]
POLICES = "dejavusans,notosans,liberationsans,arial,helvetica"


# --- Logique pure --------------------------------------------------------------
def josephus_formule(n, k):
    """Position du survivant (1..n), par récurrence."""
    r = 0
    for m in range(2, n + 1):
        r = (r + k) % m
    return r + 1


def evenements(n, k):
    """('hop', p, s) : le pointeur passe sur p (s = rang dans le décompte),
    ('kill', p, s) : p est éliminé, ('win', p, 0) : p survit."""
    cercle = list(range(1, n + 1))
    ev = []
    debut = 0
    while len(cercle) > 1:
        for s in range(k):
            ev.append(("hop", cercle[(debut + s) % len(cercle)], s))
        idx = (debut + k - 1) % len(cercle)
        p = cercle.pop(idx)
        ev[-1] = ("kill", p, k - 1)
        debut = idx % len(cercle)
    ev.append(("win", cercle[0], 0))
    return ev


# --- Petits utilitaires graphiques ---------------------------------------------
def melange(c1, c2, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(a + (b - a) * t) for a, b in zip(c1, c2))


def couleur_hsv(i, n):
    r, g, b = colorsys.hsv_to_rgb(i / n, 0.55, 0.95)
    return int(r * 255), int(g * 255), int(b * 255)


def disque(surface, couleur, pos, rayon):
    x, y, r = int(pos[0]), int(pos[1]), max(1, int(rayon))
    if gfxdraw:
        gfxdraw.filled_circle(surface, x, y, r, couleur)
        gfxdraw.aacircle(surface, x, y, r, couleur)
    else:
        pygame.draw.circle(surface, couleur, (x, y), r)


# --- Sons synthétisés (aucun fichier à fournir) --------------------------------
def onde(f0, f1, duree, vol=0.3, taux=22050):
    n = int(taux * duree)
    data = array.array("h")
    phase = 0.0
    for i in range(n):
        t = i / n
        phase += 2 * math.pi * (f0 + (f1 - f0) * t) / taux
        env = (1 - t) ** 1.5 * min(1.0, i / 80)
        data.append(int(32767 * vol * env * math.sin(phase)))
    return data


def creer_sons():
    if pygame.mixer.get_init() != (22050, -16, 1):
        return None
    son = lambda d: pygame.mixer.Sound(buffer=d.tobytes())
    fanfare = array.array("h")
    for f, d in ((523, 0.14), (659, 0.14), (784, 0.14), (1047, 0.55)):
        fanfare.extend(onde(f, f, d, 0.35))
    return {
        "tick": [son(onde(420 + 38 * s, 420 + 38 * s, 0.04, 0.22)) for s in range(30)],
        "mort": son(onde(330, 70, 0.30, 0.45)),
        "win": son(fanfare),
        "clic": son(onde(700, 900, 0.05, 0.25)),
    }


# --- Le jeu --------------------------------------------------------------------
class Jeu:
    def __init__(self, ecran):
        self.ecran = ecran
        self.polices = {}
        self.cache_lueur = {}
        self.temps = 0.0
        self.n, self.k, self.delai = 12, 3, 0.11
        self.choix = None
        self.victoires = self.parties = 0
        self.son_actif = True
        self.sons = creer_sons()
        self.tenu, self.acc = {}, {}
        self.fond = self.faire_fond()
        self.etoiles = [(random.randint(0, PANEL_X), random.randint(0, H),
                         random.uniform(1, 2.4), random.uniform(0, 6.28)) for _ in range(80)]
        self.reset()

    # -- Préparation ---------------------------------------------------------------
    def faire_fond(self):
        fond = pygame.Surface((L, H))
        for y in range(H):
            pygame.draw.line(fond, melange(BG_HAUT, BG_BAS, y / H), (0, y), (L, y))
        return fond

    def reset(self):
        n = self.n
        if self.choix is not None and self.choix > n:
            self.choix = None
        r = min(28, int(RAYON * math.sin(math.pi / n) * 0.85))
        self.gens = []
        for p in range(1, n + 1):
            a = -math.pi / 2 + 2 * math.pi * (p - 1) / n
            self.gens.append({"p": p, "x": CX + RAYON * math.cos(a), "y": CY + RAYON * math.sin(a),
                              "r": r, "c": couleur_hsv(p - 1, n), "etat": "vivant", "t": 0.0})
        self.etat = "attente"          # attente -> course -> fin
        self.ev, self.i = [], 0
        self.restants = n
        self.timer = 0.0
        self.bloque = False
        self.particules, self.ondes = [], []
        self.angle = -math.pi / 2
        self.cible = None
        self.pointeur_actif = False
        self.couleur_pointeur = FG
        self.indice = False
        self.message = ""
        self.verdict = None
        self.fete = 0.0

    # -- Actions du joueur -----------------------------------------------------------
    def jouer_son(self, nom, s=0):
        if not (self.son_actif and self.sons):
            return
        son = self.sons[nom]
        (son[s] if isinstance(son, list) else son).play()

    def choisir(self, pos):
        if self.etat == "course":
            return
        for g in self.gens:
            if math.hypot(pos[0] - g["x"], pos[1] - g["y"]) <= g["r"] + 5:
                if self.etat == "fin":
                    self.reset()
                    g = self.gens[g["p"] - 1]
                self.choix = g["p"]
                self.message = ""
                self.jouer_son("clic")
                return

    def lancer(self):
        if self.etat == "course":
            return
        if self.etat == "fin":
            self.reset()
        if self.choix is None:
            self.message = "Clique d'abord sur ta place\ndans le cercle !"
            return
        self.ev, self.i = evenements(self.n, self.k), 0
        self.etat, self.timer, self.message = "course", 0.4, ""

    def donner_indice(self):
        if self.etat == "attente":
            self.indice = True

    def changer(self, attr, delta):
        if self.etat == "course":
            return
        if attr == "n":
            nouveau = max(2, min(40, self.n + delta))
            if nouveau == self.n:
                return
            self.n = nouveau
        else:
            nouveau = max(2, min(30, self.k + delta))
            if nouveau == self.k:
                return
            self.k = nouveau
        self.reset()

    def changer_vitesse(self, facteur):
        self.delai = max(0.02, min(0.5, self.delai * facteur))

    def touches_maintenues(self, dt):
        """Répétition automatique des flèches quand on les garde appuyées."""
        pressees = pygame.key.get_pressed()
        for touche, (attr, delta) in {pygame.K_UP: ("n", 1), pygame.K_DOWN: ("n", -1),
                                      pygame.K_RIGHT: ("k", 1), pygame.K_LEFT: ("k", -1)}.items():
            if pressees[touche]:
                self.tenu[touche] = self.tenu.get(touche, 0.0) + dt
                if self.tenu[touche] > 0.35:
                    self.acc[touche] = self.acc.get(touche, 0.0) + dt
                    while self.acc[touche] > 0.07:
                        self.acc[touche] -= 0.07
                        self.changer(attr, delta)
            else:
                self.tenu[touche] = self.acc[touche] = 0.0

    # -- Déroulement -------------------------------------------------------------------
    def suivant(self):
        type_, p, s = self.ev[self.i]
        self.i += 1
        g = self.gens[p - 1]
        if type_ == "hop":
            self.cible, self.pointeur_actif, self.couleur_pointeur = g, True, FG
            self.timer = self.delai
            self.jouer_son("tick", s)
        elif type_ == "kill":
            self.cible, self.pointeur_actif, self.couleur_pointeur = g, True, ROUGE
            g["etat"], g["t"] = "mourant", 0.0
            self.bloque = True
            self.explosion(g)
            self.jouer_son("mort")
        else:
            self.gagner(g)

    def gagner(self, g):
        g["etat"], g["t"] = "gagnant", 0.0
        self.etat, self.pointeur_actif = "fin", False
        gagne = g["p"] == self.choix
        if not self.indice:
            self.parties += 1
            self.victoires += int(gagne)
        self.verdict = ("Gagné !", OR) if gagne else (f"Perdu (tu étais la {self.choix})", ROUGE)
        self.fete = 3.0
        self.confettis(g["x"], g["y"], 140)
        self.jouer_son("win")

    def explosion(self, g):
        self.ondes.append([g["x"], g["y"], 0.0])
        for _ in range(26):
            a, v = random.uniform(0, 6.28), random.uniform(60, 260)
            self.particules.append([g["x"], g["y"], math.cos(a) * v, math.sin(a) * v,
                                    random.uniform(0.4, 0.9), 0.9, random.choice((g["c"], ROUGE)),
                                    random.randint(2, 4), 0.0])

    def confettis(self, x, y, nombre):
        for _ in range(nombre):
            a, v = random.uniform(-3.4, 0.25), random.uniform(120, 520)
            self.particules.append([x, y, math.cos(a) * v, math.sin(a) * v - 120,
                                    random.uniform(1.6, 2.8), 2.8, random.choice(CONFETTIS),
                                    random.randint(4, 8), 520.0])

    # -- Mise à jour (appelée à chaque image) ------------------------------------------
    def update(self, dt):
        self.temps += dt

        for g in self.gens:
            if g["etat"] == "mourant":
                g["t"] += dt
                if g["t"] >= DUREE_MORT:
                    g["etat"] = "mort"
                    self.restants -= 1
                    self.bloque = False
                    self.timer = self.delai
                    self.pointeur_actif = False
            elif g["etat"] == "gagnant":
                g["t"] += dt

        if self.etat == "course" and not self.bloque:
            self.timer -= dt
            if self.timer <= 0:
                self.suivant()

        if self.cible is not None:  # le pointeur glisse vers sa cible par le plus court chemin
            visee = math.atan2(self.cible["y"] - CY, self.cible["x"] - CX)
            ecart = (visee - self.angle + math.pi) % (2 * math.pi) - math.pi
            vitesse = max(14.0, 3.0 / self.delai)
            self.angle += ecart * (1 - math.exp(-dt * vitesse))

        if self.fete > 0:
            self.fete -= dt
            if random.random() < dt * 4:
                self.confettis(random.randint(80, PANEL_X - 80), random.randint(80, 300), 35)

        for part in self.particules:
            part[0] += part[2] * dt
            part[1] += part[3] * dt
            part[3] += part[8] * dt
            part[4] -= dt
        self.particules = [p for p in self.particules if p[4] > 0]
        for onde_ in self.ondes:
            onde_[2] += dt
        self.ondes = [o for o in self.ondes if o[2] < 0.5]

    def verdict_gagnant(self):
        for g in self.gens:
            if g["etat"] == "gagnant":
                return g["p"]
        return 1

    # -- Dessin ----------------------------------------------------------------------------
    def police(self, taille, gras=False):
        cle = (taille, gras)
        if cle not in self.polices:
            self.polices[cle] = pygame.font.SysFont(POLICES, taille, bold=gras)
        return self.polices[cle]

    def texte(self, chaine, taille, couleur, pos, gras=False, centre=True):
        image = self.police(taille, gras).render(chaine, True, couleur)
        rect = image.get_rect()
        if centre:
            rect.center = (int(pos[0]), int(pos[1]))
        else:
            rect.topleft = (int(pos[0]), int(pos[1]))
        self.ecran.blit(image, rect)

    def lueur(self, rayon, couleur, intensite=110):
        cle = (int(rayon), couleur, intensite)
        if cle not in self.cache_lueur:
            rayon = int(rayon)
            surface = pygame.Surface((2 * rayon, 2 * rayon), pygame.SRCALPHA)
            for i in range(rayon, 0, -2):
                pygame.draw.circle(surface, (*couleur, int(intensite * (1 - i / rayon) ** 2)),
                                   (rayon, rayon), i)
            self.cache_lueur[cle] = surface
        return self.cache_lueur[cle]

    def dessiner(self):
        e = self.ecran
        e.blit(self.fond, (0, 0))
        for x, y, taille, phase in self.etoiles:
            lumiere = 110 + 100 * math.sin(self.temps * 2 + phase)
            pygame.draw.circle(e, melange(BG_BAS, (255, 255, 255), lumiere / 255), (x, y), int(taille))
        pygame.draw.circle(e, (50, 50, 74), (CX, CY), RAYON, 1)

        self.dessiner_pointeur()
        gagnant = None
        for g in self.gens:
            if g["etat"] == "gagnant":
                gagnant = g
            else:
                self.dessiner_personne(g)
        if gagnant:
            self.dessiner_personne(gagnant)
        self.dessiner_halo()

        for x, y, t in self.ondes:
            pygame.draw.circle(e, melange(ROUGE, BG_BAS, t / 0.5), (int(x), int(y)), int(14 + t * 240), 3)
        for x, y, _, _, vie, vie_max, couleur, taille, _ in self.particules:
            c = melange(couleur, BG_BAS, 1 - vie / vie_max)
            pygame.draw.rect(e, c, (int(x), int(y), taille, taille))

        self.dessiner_centre()
        self.dessiner_panneau()

    def dessiner_pointeur(self):
        if not (self.pointeur_actif and self.cible):
            return
        ux, uy = math.cos(self.angle), math.sin(self.angle)
        fin_r = RAYON - self.cible["r"] - 16
        debut = (CX + ux * 72, CY + uy * 72)
        fin = (CX + ux * fin_r, CY + uy * fin_r)
        c = self.couleur_pointeur
        pygame.draw.line(self.ecran, c, debut, fin, 4)
        pointe = (fin[0] + ux * 16, fin[1] + uy * 16)
        gauche = (fin[0] - uy * 9, fin[1] + ux * 9)
        droite = (fin[0] + uy * 9, fin[1] - ux * 9)
        pygame.draw.polygon(self.ecran, c, [pointe, gauche, droite])

    def dessiner_halo(self):
        g = self.cible
        if self.pointeur_actif and g and g["etat"] in ("vivant", "mourant"):
            pulse = 8 + 2 * math.sin(self.temps * 14)
            pygame.draw.circle(self.ecran, self.couleur_pointeur, (int(g["x"]), int(g["y"])),
                               int(g["r"] + pulse), 3)

    def dessiner_personne(self, g):
        e, x, y, r, etat = self.ecran, g["x"], g["y"], g["r"], g["etat"]
        if etat == "vivant":
            disque(e, g["c"], (x, y), r)
            self.texte(str(g["p"]), max(11, int(r * 0.9)), BG_HAUT, (x, y), gras=True)
            if g["p"] == self.choix:
                pygame.draw.circle(e, OR, (int(x), int(y)), r + 6, 4)
            if self.indice and self.etat == "attente" and g["p"] == josephus_formule(self.n, self.k):
                pygame.draw.circle(e, BLEU, (int(x), int(y)), int(r + 8 + 2 * math.sin(self.temps * 6)), 3)
        elif etat == "mourant":
            u = g["t"] / DUREE_MORT
            echelle = max(0.0, 1 - u) ** 1.2
            secousse = math.sin(g["t"] * 70) * (1 - u) * 4
            disque(e, melange(g["c"], ROUGE, u * 3), (x + secousse, y), r * echelle)
        elif etat == "mort":
            disque(e, GRIS, (x, y), r * 0.5)
            d = r * 0.28
            pygame.draw.line(e, ROUGE, (x - d, y - d), (x + d, y + d), 3)
            pygame.draw.line(e, ROUGE, (x - d, y + d), (x + d, y - d), 3)
            if g["p"] == self.choix:
                pygame.draw.circle(e, OR, (int(x), int(y)), int(r * 0.5) + 5, 2)
        elif etat == "gagnant":
            e.blit(self.lueur(110, OR, 140), (int(x) - 110, int(y) - 110))
            rayon = r * (1.5 + 0.12 * math.sin(g["t"] * 6))
            disque(e, OR, (x, y), rayon)
            pygame.draw.circle(e, (255, 255, 255), (int(x), int(y)), int(rayon), 3)
            self.texte(str(g["p"]), int(rayon * 0.9), BG_HAUT, (x, y), gras=True)

    def dessiner_centre(self):
        if self.etat == "attente":
            if self.choix is None:
                self.texte("Clique sur", 24, FG, (CX, CY - 16), gras=True)
                self.texte("ta place", 24, FG, (CX, CY + 16), gras=True)
            else:
                self.texte("Ta place", 20, DISCRET, (CX, CY - 34))
                self.texte(str(self.choix), 56, OR, (CX, CY + 6), gras=True)
                self.texte("Espace pour lancer", 15, DISCRET, (CX, CY + 52))
        elif self.etat == "course":
            self.texte(str(self.restants), 68, FG, (CX, CY - 8), gras=True)
            self.texte("restants", 18, DISCRET, (CX, CY + 40))
        else:
            couleur, texte = self.verdict[1], self.verdict[0]
            self.texte("Survivant", 20, DISCRET, (CX, CY - 40))
            self.texte(str(self.verdict_gagnant()), 52, OR, (CX, CY - 2), gras=True)
            self.texte(texte, 20, couleur, (CX, CY + 40), gras=True)

    def dessiner_panneau(self):
        e = self.ecran
        pygame.draw.rect(e, (22, 22, 42), (PANEL_X, 0, L - PANEL_X, H))
        pygame.draw.line(e, GRIS, (PANEL_X, 0), (PANEL_X, H), 2)
        x = PANEL_X + 24
        self.texte("JOSEPHUS", 38, OR, (x, 22), gras=True, centre=False)
        self.texte("le cercle de la survie", 16, DISCRET, (x, 68), centre=False)

        y = 112
        for libelle, valeur in (("Personnes", self.n), ("Une sur", self.k)):
            self.texte(libelle, 15, DISCRET, (x, y), centre=False)
            self.texte(str(valeur), 30, FG, (x, y + 18), gras=True, centre=False)
            y += 74
        self.texte("Vitesse", 15, DISCRET, (x, y), centre=False)
        pygame.draw.rect(e, GRIS, (x, y + 26, 200, 10), border_radius=5)
        plein = int(200 * (0.5 - self.delai) / 0.48)
        pygame.draw.rect(e, BLEU, (x, y + 26, max(8, plein), 10), border_radius=5)

        y += 62
        self.texte("Score", 15, DISCRET, (x, y), centre=False)
        self.texte(f"{self.victoires} / {self.parties}", 30, FG, (x, y + 18), gras=True, centre=False)

        y += 74
        if self.indice:
            self.texte(f"Indice : la place sûre est la {josephus_formule(self.n, self.k)}", 15, BLEU,
                       (x, y), centre=False)
            self.texte("(ne compte pas au score)", 14, DISCRET, (x, y + 20), centre=False)
        for i, ligne in enumerate(self.message.split("\n")):
            if ligne:
                self.texte(ligne, 15, ROUGE, (x, y + i * 20), centre=False)

        aide = ["Clic : choisir ta place", "Espace : lancer / rejouer", "Haut/Bas : personnes",
                "Gauche/Droite : pas K", "+ / - : vitesse", "H : indice    R : nouvelle partie",
                f"M : son ({'oui' if self.son_actif and self.sons else 'non'})    Échap : quitter"]
        for i, ligne in enumerate(aide):
            self.texte(ligne, 14, DISCRET, (x, 520 + i * 22), centre=False)


# --- Boucle principale -------------------------------------------------------------------
def main():
    pygame.mixer.pre_init(22050, -16, 1, 512, allowedchanges=0)
    pygame.init()
    pygame.display.set_caption("Josephus : le cercle de la survie")
    ecran = pygame.display.set_mode((L, H))
    horloge = pygame.time.Clock()
    jeu = Jeu(ecran)

    fleches = {pygame.K_UP: ("n", 1), pygame.K_DOWN: ("n", -1),
               pygame.K_RIGHT: ("k", 1), pygame.K_LEFT: ("k", -1)}
    en_marche = True
    while en_marche:
        dt = min(horloge.tick(FPS) / 1000, 0.05)
        for evt in pygame.event.get():
            if evt.type == pygame.QUIT:
                en_marche = False
            elif evt.type == pygame.MOUSEBUTTONDOWN and evt.button == 1:
                jeu.choisir(evt.pos)
            elif evt.type == pygame.KEYDOWN:
                if evt.key == pygame.K_ESCAPE:
                    en_marche = False
                elif evt.key in (pygame.K_SPACE, pygame.K_RETURN, pygame.K_KP_ENTER):
                    jeu.lancer()
                elif evt.key == pygame.K_r and jeu.etat != "course":
                    jeu.reset()
                elif evt.key == pygame.K_h:
                    jeu.donner_indice()
                elif evt.key == pygame.K_m:
                    jeu.son_actif = not jeu.son_actif
                elif evt.key in fleches:
                    jeu.changer(*fleches[evt.key])
                elif evt.unicode in ("+", "=") or evt.key == pygame.K_KP_PLUS:
                    jeu.changer_vitesse(0.8)
                elif evt.unicode == "-" or evt.key == pygame.K_KP_MINUS:
                    jeu.changer_vitesse(1.25)
        jeu.touches_maintenues(dt)
        jeu.update(dt)
        jeu.dessiner()
        pygame.display.flip()

    pygame.quit()
    sys.exit()


if __name__ == "__main__":
    main()
