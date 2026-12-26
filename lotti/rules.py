"""Parole chiave (italiano, inglese, tedesco, francese, spagnolo) usate per leggere i titoli.

Ogni rarità ha una lista di espressioni regolari che vengono cercate nel titolo già
normalizzato (minuscolo, senza accenti). L'ordine conta: le rarità più specifiche
vengono prima, così "full art" non viene contato anche come "art".
"""

# --- conteggio carte ----------------------------------------------------------------
CARD_WORDS = (r"(?:carte|carta|cards?|karten|karte|cartes|cartas|stk|stuck|pz|pezzi|pcs|pieces"
              r"|einzelkarten|singles?)")
LOT_WORDS = r"(?:lotto|lotti|lot|lote|konvolut|sammlung|collezione|collection|coleccion|paket|bundle)"

# --- rarità Pokémon -----------------------------------------------------------------
POKEMON_HITS = [
    ("sir", [r"special illustration(?: rare)?", r"\bsir\b", r"\bsar\b", r"special art rare"]),
    ("alt_art", [r"alt(?:ernate|ernative)?[ -]?arts?", r"\baa\b"]),
    ("ir", [r"illustration rares?", r"\bir\b", r"\bar\b(?! ?\d{2})", r"art rare"]),
    ("secret", [r"secret(?: rare)?s?", r"rainbow(?: rare)?s?", r"\bgold(?: rare|en)?s?\b", r"hyper rares?",
                r"geheim\w*", r"secrete?s?"]),
    ("full_art", [r"full ?arts?", r"\bfa\b", r"vollbild\w*"]),
    ("trainer_gallery", [r"trainer gallery", r"\btg\d*\b", r"galarian gallery", r"\bgg\d*\b"]),
    ("vmax", [r"\bv ?max\b"]),
    ("vstar", [r"\bv ?star\b"]),
    ("gx", [r"\bgx\b"]),
    ("ex", [r"\bex\b"]),
    ("v", [r"\bv\b"]),
    ("radiant", [r"radiant", r"radiosi?\w*", r"strahlend\w*"]),
    ("shiny", [r"shiny", r"cromatic\w*", r"schillernd\w*", r"chromatique\w*", r"variocolor\w*"]),
    ("first_ed", [r"(?:1st|first|prima|1a|1\.?) ?(?:ed|edition|edizione|edition|auflage)\b"]),
    ("graded", [r"\bpsa ?\d*\b", r"\bbgs\b", r"\bcgc\b", r"graded", r"gradat\w*", r"gegradet"]),
    ("ultra_rare", [r"ultra rares?", r"\bur\b"]),
    ("reverse", [r"reverse(?: holo)?s?", r"\brh\b"]),
    ("holo", [r"holos?\b", r"holografic\w*", r"holographic\w*", r"olografic\w*"]),
    ("promo", [r"promos?\b"]),
    ("rare", [r"\brares?\b", r"\brare\b", r"selten\w*", r"\brar\b"]),
]

# --- rarità Yu-Gi-Oh! ---------------------------------------------------------------
YUGIOH_HITS = [
    ("starlight", [r"starlight(?: rare)?s?"]),
    ("ghost", [r"ghost(?: rare)?s?"]),
    ("collectors", [r"collector'?s? rares?", r"\bcr\b"]),
    ("qcsr", [r"quarter century(?: secret)?(?: rare)?s?", r"\bqcsr\b", r"\bqcr\b", r"25th secret"]),
    ("ultimate", [r"ultimate(?: rare)?s?"]),
    ("prismatic", [r"prismatic(?: secret)?(?: rare)?s?"]),
    ("platinum", [r"platinum(?: secret)?(?: rare)?s?"]),
    ("gold", [r"gold(?: secret)?(?: rare)?s?", r"premium gold"]),
    ("secret", [r"secret(?: rare)?s?", r"geheim\w*", r"segret\w*", r"\bscr\b"]),
    ("ultra", [r"ultra(?: rare)?s?"]),
    ("super", [r"super(?: rare)?s?"]),
    ("first_ed", [r"(?:1st|first|prima|1a|1\.?) ?(?:ed|edition|edizione|auflage)\b"]),
    ("graded", [r"\bpsa ?\d*\b", r"\bbgs\b", r"\bcgc\b", r"graded", r"gradat\w*", r"gegradet"]),
    ("holo", [r"holos?\b"]),
    ("rare", [r"\brares?\b", r"selten\w*", r"\brar\b"]),
]

HITS = {"pokemon": POKEMON_HITS, "yugioh": YUGIOH_HITS}

# "solo EX", "only holo", "nur ex": tutte le carte del lotto sono di quel tipo
ONLY_WORDS = r"(?:solo|only|nur|seulement|uniquement|solamente|tutte|all)"

# --- segnali che fanno scartare l'annuncio ------------------------------------------
FAKE = [r"\bfake\b", r"\bproxy\b", r"\bproxies\b", r"\borica\b", r"replica", r"custom", r"\bgold ?metal\b",
        r"metal cards?", r"karten aus metall", r"carte in metallo", r"non original\w*", r"not original",
        r"falsch\w*", r"\bfalse?\b", r"nachdruck", r"ristampa non"]
DIGITAL = [r"\bcodes?\b", r"codici", r"\bcodice\b", r"code cards?", r"\bonline\b", r"\bptcgo\b", r"\blive\b"]
EMPTY = [r"\bvuot[oaie]\b", r"\bleer\b", r"\bempty\b", r"\bvide\b", r"\bvacio\b", r"sleeves?", r"bustine protettive",
         r"deck ?box", r"porta ?carte", r"raccoglitore senza", r"solo raccoglitore", r"\bplaymat\b", r"tappetino",
         r"\bdisplay vuoto\b"]
MYSTERY = [r"myster(?:y|ie)", r"misteriosa", r"wundert\w*", r"\bfino a\b", r"\bbis zu\b", r"jusqu'?a", r"\bhasta\b",
           r"\bup to\b", r"\bfrom\b \d+ ?(?:€|eur)", r"\bgarantit\w*", r"\bgarantiert\b", r"\bguaranteed\b",
           r"repack", r"\bgod ?pack\b"]
SEALED = [r"booster ?box", r"\bdisplay\b", r"\betb\b", r"elite trainer", r"sigillat\w*", r"versiegelt",
          r"\bsealed\b", r"scelle\w*", r"sellad\w*", r"\bbooster\b", r"\bbustine\b(?! protettive)", r"\bbuste\b",
          r"blister", r"collection box", r"\btins?\b", r"structure deck", r"\bcase\b"]
DAMAGED = [r"rovinat\w*", r"danneggiat\w*", r"usurat\w*", r"beschadigt", r"bespielt", r"\bplayed\b",
           r"\bpoor\b", r"\bdamaged\b", r"abime\w*", r"danad\w*", r"(?<!\d)(?<!\d )\bhp\b(?! ?\d)", r"heavily"]

# Negazioni: "never played", "non rovinate", "unbespielt" dicono che la carta NON è rovinata.
# Si tolgono dal titolo prima di cercare le parole di DAMAGED e la condizione delle carte retro.
NOT_DAMAGED = [r"\b(?:never|not|non|un) ?played\b(?! (?:much|often|a lot|very))", r"\bnot (?:damaged|poor)\b",
               r"\bnon (?:e |sono )?(?:rovinat|danneggiat|usurat)\w*", r"\bunbespielt\b",
               r"\bnicht (?:beschadigt|bespielt)\b", r"\bnon abime\w*", r"\bno danad\w*",
               r"\bmai (?:giocat|usat)\w*"]

# Lingua delle carte dichiarata nel titolo (italiano, inglese, tedesco, francese, spagnolo)
LANGUAGE = {
    "japanese": [r"japan\w*", r"giappones\w*", r"japones\w*", r"japonais\w*", r"\bjp\b", r"\bjpn\b", r"\bjap\b",
                 r"-jp\d{3}\b"],
    "korean": [r"korea\w*", r"corean\w*", r"coreen\w*", r"koreanisch", r"\bkor\b", r"\bkr\b", r"-kr\d{3}\b"],
    "chinese": [r"chines\w*", r"cines\w*", r"chinois\w*", r"\bchn\b", r"\bcn\b", r"s-?chinese", r"t-?chinese",
                r"simplified", r"traditional chinese"],
    "italian": [r"\bital\w*", r"\bita\b", r"italien\w*", r"italiano", r"-it\d{3}\b"],
    "english": [r"\benglish\b", r"\beng\b", r"\binglese\b", r"englisch\w*", r"anglais\w*", r"\bingles\w*",
                r"-en\d{3}\b"],
    "german": [r"\bdeutsch\w*", r"\bgerman\b", r"tedesc\w*", r"allemand\w*", r"\baleman\w*", r"\bdt\.?\b",
               r"-de\d{3}\b", r"\bger\b"],
    "french": [r"francais\w*", r"\bfrench\b", r"frances\w*", r"franzosisch\w*", r"\bvf\b",
               r"-fr\d{3}\b"],
    "spanish": [r"espanol\w*", r"\bspanish\b", r"spagnol\w*", r"spanisch\w*", r"espagnol\w*", r"castellano",
                r"-sp\d{3}\b", r"\besp\b"],
    "portuguese": [r"portugu\w*", r"-pt\d{3}\b"],
    "dutch": [r"\bdutch\b", r"nederlands\w*", r"olandes\w*", r"niederlandisch\w*"],
    "polish": [r"\bpolish\b", r"polski\w*", r"polacc\w*"],
    "russian": [r"russian", r"russ[oa]\b", r"russisch\w*"],
    "thai": [r"\bthai\b", r"tailandes\w*"],
    "indonesian": [r"indonesian?", r"indonesian\w*"],
}

# lingua probabile quando il titolo non la dice: dal Paese da cui spedisce il venditore
COUNTRY_LANGUAGE = {
    "IT": "italian", "SM": "italian", "DE": "german", "AT": "german", "CH": "german", "FR": "french",
    "BE": "french", "LU": "french", "ES": "spanish", "GB": "english", "US": "english", "CA": "english",
    "AU": "english", "IE": "english", "NZ": "english", "JP": "japanese", "KR": "korean", "CN": "chinese",
    "HK": "chinese", "TW": "chinese", "NL": "dutch", "PL": "polish", "PT": "portuguese",
}
LANGUAGE_LABEL = {"italian": "italiano", "english": "inglese", "japanese": "giapponese", "korean": "coreano",
                  "chinese": "cinese", "german": "tedesco", "french": "francese", "spanish": "spagnolo",
                  "portuguese": "portoghese", "dutch": "olandese", "polish": "polacco", "russian": "russo",
                  "thai": "thailandese", "indonesian": "indonesiano"}

OTHER_GAMES = {
    "pokemon": [r"yu-?gi-?oh", r"\bygo\b", r"\bmagic\b(?! ?ian)", r"\bmtg\b", r"one piece", r"digimon", r"lorcana",
                r"dragon ?ball", r"naruto", r"panini", r"calciatori", r"fifa"],
    "yugioh": [r"pokemon", r"\bmagic\b(?! ?ian)", r"\bmtg\b", r"one piece", r"digimon", r"lorcana", r"dragon ?ball",
               r"naruto", r"panini", r"calciatori", r"fifa"],
}

GAME_WORDS = {"pokemon": [r"pokemon", r"pokémon", r"\bpkmn\b", r"\bptcg\b"],
              "yugioh": [r"yu-?gi-?oh", r"\bygo\b", r"yugi\b"]}

def YEAR(y):
    """Un anno, ma non quando è il numero di carte ("lotto 2000 carte", "2000 cards")."""
    return rf"(?<!{LOT_WORDS[3:-1].split('|')[0]} )\b{y}\b(?!\s*\+?\s*x?\s*{CARD_WORDS})"


VINTAGE = {
    "pokemon": [r"set base", r"base set", r"grundset", r"\bwotc\b", r"wizards", r"jungle", r"fossil",
                r"team rocket", r"\bneo\b", r"gym (?:heroes|challenge)", YEAR(r"199[5-9]"), YEAR(r"200[0-3]"),
                r"\bvintage\b", r"old ?school", r"anni ?90", r"\be-?reader\b", r"expedition", r"aquapolis",
                r"skyridge"],
    "yugioh": [r"\blob\b", r"\bmrd\b", r"\bsrl\b", r"\bpsv\b", r"\blon\b", YEAR(r"200[0-5]"), r"\bvintage\b",
               r"old ?school", r"legend of blue eyes", r"metal raiders", r"spell ruler", r"pharaoh'?s servant"],
}
