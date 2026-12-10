"""Kengetallen van de hoofdtekst: hash, simhash, Flesch-Douma en zinnen (pure functies)."""
import unittest

from app.features.launch_checklist.services.text_metrics import (
    count_sentences,
    count_syllables,
    flesch_douma,
    hamming,
    normalize,
    prose_sentences,
    simhash,
    text_facts,
    text_hash,
)

SUBJECTS = ["De loodgieter", "Onze monteur", "Het team", "Een vakman", "De planner", "Jan", "Petra", "De klant"]
VERBS = ["repareert", "controleert", "vervangt", "plaatst", "bekijkt", "reinigt", "meet", "test"]
OBJECTS = ["de dakgoot", "de cv-ketel", "het riool", "de kraan", "een boiler", "de afvoer", "het filter", "de leiding"]
PLACES = ["in Utrecht", "in Zeist", "op maandag", "na de lunch", "in de kelder", "op zolder", "bij de buren", "vandaag"]


def article(seed: int = 0, sentences: int = 40) -> str:
    """Tekst met veel verschillende zinnen (deterministisch)."""
    out = []
    for i in range(sentences):
        n = i + seed
        out.append(f"{SUBJECTS[n % 8]} {VERBS[(n * 3) % 8]} {OBJECTS[(n * 5 + 1) % 8]} "
                   f"{PLACES[(n * 7 + 2) % 8]} en schrijft rapport {n}.")
    return " ".join(out)


class NormalizeAndHashTest(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize("  Hallo,   WERELD!\nDit is—een test_1. "), "hallo wereld dit is een test_1")

    def test_hash_ignores_case_punctuation_and_spacing(self):
        text = article()
        variant = text.upper().replace(".", " !!  ")
        self.assertIsNotNone(text_hash(text))
        self.assertEqual(text_hash(text), text_hash(variant))
        self.assertEqual(len(text_hash(text)), 32)

    def test_hash_differs_for_other_text(self):
        self.assertNotEqual(text_hash(article(0)), text_hash(article(1)))

    def test_hash_none_below_200_chars(self):
        self.assertIsNone(text_hash("Korte tekst. " * 10))
        self.assertIsNone(text_hash(""))


class SimhashTest(unittest.TestCase):
    def test_format(self):
        value = simhash(article())
        self.assertEqual(len(value), 16)
        int(value, 16)

    def test_one_changed_sentence_is_close(self):
        text = article()
        changed = text.replace("en schrijft rapport 7.", "en belt daarna de klant terug over de offerte.")
        self.assertNotEqual(text, changed)
        self.assertLessEqual(hamming(simhash(text), simhash(changed)), 8)

    def test_other_text_is_far(self):
        other = " ".join(
            f"Zin {i} gaat over {w} en verder niets bijzonders hier."
            for i, w in enumerate(["koffie", "fietsen", "tuinen", "honden", "boeken", "treinen"] * 6)
        )
        self.assertGreaterEqual(hamming(simhash(article()), simhash(other)), 16)

    def test_none_below_50_words(self):
        self.assertIsNone(simhash("een twee drie " * 16))
        self.assertIsNotNone(simhash("een twee drie " * 17))


class ReadabilityTest(unittest.TestCase):
    def test_syllables(self):
        self.assertEqual(count_syllables("huis"), 1)
        self.assertEqual(count_syllables("ijs"), 1)
        self.assertEqual(count_syllables("loodgieter"), 3)
        self.assertEqual(count_syllables("ideeën"), 3)
        self.assertEqual(count_syllables("rtl"), 1)

    def test_sentences(self):
        self.assertEqual(count_sentences("Dit is een zin. En nog een! Klopt dat? Ja"), 4)
        # Een regelovergang (grens tussen blokken) is ook een zinsgrens; lege stukken tellen niet.
        self.assertEqual(count_sentences("Kop van de pagina\nTekst. \n\n  \n3.5 meter"), 3)
        self.assertEqual(count_sentences("Prijs 3.50 euro per stuk."), 1)
        self.assertEqual(count_sentences(""), 0)

    def test_short_simple_sentences_score_higher(self):
        simple = "Wij zijn er voor u. Bel ons op. Wij doen het snel. " * 15
        hard = ("Onze gecertificeerde installatiespecialisten optimaliseren uw verwarmingsinstallatie "
                "met geavanceerde energiebesparende technologieën en uitgebreide onderhoudscontracten, "
                "waarbij duurzaamheidsoverwegingen en kostenefficiëntie centraal staan. ") * 6
        easy_score, hard_score = flesch_douma(simple), flesch_douma(hard)
        self.assertIsNotNone(easy_score)
        self.assertIsNotNone(hard_score)
        self.assertGreater(easy_score, hard_score + 40)
        self.assertEqual(easy_score, round(easy_score, 1))

    def test_list_of_names_is_not_prose(self):
        # Een overzicht met namen (geen leestekens, korte regels) is geen lopende tekst.
        names = "\n".join(["Installatiebedrijf Vandersteen", "Fysiotherapiepraktijk", "Hoveniersbedrijf Groenendaal"] * 40)
        self.assertIsNone(flesch_douma(names))
        self.assertEqual(text_facts(names)["sentences"], 0)
        # Korte zinnen mét leesteken tellen wel; een kop van vijf woorden ook.
        self.assertEqual(len(prose_sentences("Bel ons op. Snel!\nOnze diensten\nRaak geïnspireerd door eerdere projecten\n")), 3)

    def test_formula(self):
        # 100 woorden van 1 lettergreep in 10 zinnen: 206,835 − 0,93 × 10 − 77 × 1.
        text = " ".join(["Het is zo dat wij hier nu ook wel gaan."] * 10)
        self.assertAlmostEqual(flesch_douma(text), 206.835 - 9.3 - 77, delta=0.06)

    def test_none_below_100_words(self):
        self.assertIsNone(flesch_douma("Een korte zin. " * 33))
        self.assertIsNone(flesch_douma("123 456 " * 100))  # getallen tellen niet als woord


class TextFactsTest(unittest.TestCase):
    def test_keys(self):
        facts = text_facts(article())
        self.assertEqual(set(facts), {"text_hash", "simhash", "flesch", "sentences"})
        self.assertEqual(facts["sentences"], 40)

    def test_empty(self):
        self.assertEqual(text_facts(""), {"text_hash": None, "simhash": None, "flesch": None, "sentences": 0})


if __name__ == "__main__":
    unittest.main()
