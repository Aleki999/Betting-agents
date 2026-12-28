"""One spelling per team, whatever the source calls it."""
import re
import unicodedata

# Words that only say "club" or a founding year.
_NOISE = set("fc afc cf ac acf as ssc ss us ud cd rcd rc ca sd sv vfl vfb tsg fsv sc bc osc losc "
             "ogc aj ea sco club de calcio futbol the and 1 04 05 1899 1846 1901 1907 1909 1913 1919 "
             "e v ev balompie".split())

_ALIASES = {
    # England
    "man united": "manchester united", "man utd": "manchester united", "man city": "manchester city",
    "nottm forest": "nottingham forest", "nottingham": "nottingham forest",
    "tottenham hotspur": "tottenham", "spurs": "tottenham",
    "wolverhampton wanderers": "wolves", "wolverhampton": "wolves", "newcastle united": "newcastle",
    "west ham united": "west ham", "brighton hove albion": "brighton", "leeds united": "leeds",
    "leicester city": "leicester", "norwich city": "norwich", "cardiff city": "cardiff",
    "huddersfield town": "huddersfield", "west bromwich albion": "west brom", "ipswich town": "ipswich",
    "luton town": "luton", "sheffield utd": "sheffield united", "hull city": "hull",
    "coventry city": "coventry", "stoke city": "stoke", "swansea city": "swansea",
    # Spain
    "ath madrid": "atletico madrid", "atletico": "atletico madrid", "atl madrid": "atletico madrid",
    "ath bilbao": "athletic bilbao", "athletic": "athletic bilbao", "bilbao": "athletic bilbao",
    "sociedad": "real sociedad", "real betis": "betis", "real betis sevilla": "betis",
    "espanol": "espanyol", "espanyol barcelona": "espanyol", "vallecano": "rayo vallecano",
    "rayo vallecano madrid": "rayo vallecano", "celta": "celta vigo", "deportivo alaves": "alaves",
    "la coruna": "deportivo la coruna", "deportivo": "deportivo la coruna", "deportivo a coruna": "deportivo la coruna", "sp gijon": "sporting gijon",
    "real oviedo": "oviedo", "real valladolid": "valladolid", "santander": "racing santander",
    "real racing": "racing santander", "racing": "racing santander", "real racing santander": "racing santander",
    # Germany
    "bayern munich": "bayern", "bayern munchen": "bayern", "borussia dortmund": "dortmund",
    "bayer leverkusen": "leverkusen", "mgladbach": "monchengladbach",
    "borussia monchengladbach": "monchengladbach", "borussia mgladbach": "monchengladbach",
    "m gladbach": "monchengladbach", "gladbach": "monchengladbach", "ein frankfurt": "frankfurt", "eintracht frankfurt": "frankfurt",
    "cologne": "koln", "werder bremen": "bremen", "rasenballsport leipzig": "leipzig", "rb leipzig": "leipzig",
    "hertha berlin": "hertha", "hertha bsc": "hertha", "schalke 04": "schalke", "st pauli": "st pauli",
    "hamburger": "hamburg", "hamburger hsv": "hamburg", "hsv": "hamburg", "greuther furth": "furth",
    "spvgg greuther furth": "furth", "arminia bielefeld": "bielefeld", "darmstadt 98": "darmstadt",
    "fortuna dusseldorf": "dusseldorf", "hannover 96": "hannover", "holstein kiel": "kiel",
    "union": "union berlin", "elversberg 07": "elversberg", "sc paderborn 07": "paderborn",
    "paderborn 07": "paderborn",
    # Italy
    "internazionale": "inter", "inter milan": "inter", "internazionale milano": "inter",
    "hellas verona": "verona", "atalanta bergamasca": "atalanta", "spal 2013": "spal",
    "como 1907": "como", "parma 1913": "parma", "bologna 1909": "bologna", "pisa sporting": "pisa",
    # France
    "paris sg": "paris saint germain", "psg": "paris saint germain",
    "olympique lyonnais": "lyon", "olympique lyon": "lyon", "olympique marseille": "marseille",
    "stade rennais": "rennes", "stade brestois 29": "brest", "stade brestois": "brest",
    "stade reims": "reims", "racing lens": "lens", "strasbourg alsace": "strasbourg",
    "racing strasbourg": "strasbourg", "st etienne": "saint etienne", "havre": "le havre",
    "le havre": "le havre", "clermont foot": "clermont", "clermont foot 63": "clermont",
    "montpellier herault": "montpellier", "toulouse football": "toulouse", "nimes olympique": "nimes",
    "estac troyes": "troyes", "es troyes": "troyes", "stade brest 29": "brest", "dijon fco": "dijon", "girondins bordeaux": "bordeaux",
    "le mans 72": "le mans",
}


def _plain(name: str) -> str:
    text = unicodedata.normalize("NFKD", name.replace("ß", "ss").replace("ø", "o"))
    return text.encode("ascii", "ignore").decode().lower().replace("'", "").replace(".", " ")


def squad(name: str) -> str:
    """Esports team."""
    words = re.findall(r"[a-z0-9]+", _plain(name))
    return " ".join(w for w in words if w not in ("team", "esports", "esport", "gaming")) or name.lower()


def club(name: str) -> str:
    """Soccer club."""
    words = [w for w in re.split(r"[^a-z0-9]+", _plain(name)) if w and w not in _NOISE]
    short = " ".join(words) or name.lower()
    return _ALIASES.get(short, short)
