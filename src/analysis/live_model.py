"""
Point d'accroche pour un modèle exécuté en direct sur les images
(par exemple un classifieur poisson / bullage).

Aucun modèle n'est fourni pour l'instant. Un modèle se branche en
l'ajoutant à MainWindow.live_models : à chaque image analysée pendant
que l'enregistrement est actif, analyze() reçoit l'image et sa trace de
détection ; son résultat est rangé dans la trace de l'image, sous
"model_outputs" > nom du modèle, et describe() est recopié dans le JSON
video_part ("live_models"). Le Reader peut ainsi relire les deux, calés
image par image sur la vidéo.

analyze() est appelé dans la boucle d'affichage : un modèle lent doit
travailler sur une image réduite, ou seulement quand des cellules sont
déclenchées.
"""


class LiveModel:
    name = "modele"
    version = "0"

    def describe(self):
        """Identité et réglages du modèle, recopiés dans le JSON video_part."""
        return {
            "name": self.name,
            "version": self.version,
        }

    def analyze(self, frame, record):
        """
        Analyse une image. record contient déjà la détection de
        mouvement (cellules déclenchées, zones en mouvement).

        Retourne un dictionnaire JSON-sérialisable (ex. {"label":
        "poisson", "score": 0.91, "boxes": [...]}) ou None si le modèle
        ne se prononce pas sur cette image.
        """
        raise NotImplementedError


def run_live_models(models, frame, record, logger=None):
    """
    Exécute les modèles sur une image et range leurs résultats dans
    record["model_outputs"]. Un modèle en erreur est ignoré pour cette
    image : il ne doit jamais interrompre la détection.
    """
    outputs = {}

    for model in models:
        try:
            output = model.analyze(frame, record)

        except Exception as error:
            if logger is not None:
                logger.warning("Modèle en direct %s en erreur : %s", model.name, error)
            continue

        if output is not None:
            outputs[model.name] = output

    if outputs:
        record["model_outputs"] = outputs

    return record
