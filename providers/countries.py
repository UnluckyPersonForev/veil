"""ISO 3166 alpha-2 (lowercase) -> English name, plus reverse lookup helpers."""
NAMES = {'ad': 'Andorra', 'ae': 'United Arab Emirates', 'al': 'Albania', 'am': 'Armenia', 'ar': 'Argentina', 'at': 'Austria', 'au': 'Australia', 'az': 'Azerbaijan', 'ba': 'Bosnia and Herzegovina', 'bd': 'Bangladesh', 'be': 'Belgium', 'bg': 'Bulgaria', 'bh': 'Bahrain', 'bo': 'Bolivia', 'br': 'Brazil', 'by': 'Belarus', 'ca': 'Canada', 'ch': 'Switzerland', 'cl': 'Chile', 'cn': 'China', 'co': 'Colombia', 'cr': 'Costa Rica', 'cy': 'Cyprus', 'cz': 'Czechia', 'de': 'Germany', 'dk': 'Denmark', 'do': 'Dominican Republic', 'dz': 'Algeria', 'ec': 'Ecuador', 'ee': 'Estonia', 'eg': 'Egypt', 'es': 'Spain', 'fi': 'Finland', 'fr': 'France', 'gb': 'United Kingdom', 'ge': 'Georgia', 'gr': 'Greece', 'gt': 'Guatemala', 'hk': 'Hong Kong', 'hr': 'Croatia', 'hu': 'Hungary', 'id': 'Indonesia', 'ie': 'Ireland', 'il': 'Israel', 'im': 'Isle of Man', 'in': 'India', 'iq': 'Iraq', 'ir': 'Iran', 'is': 'Iceland', 'it': 'Italy', 'jp': 'Japan', 'ke': 'Kenya', 'kh': 'Cambodia', 'kr': 'South Korea', 'kz': 'Kazakhstan', 'la': 'Laos', 'lb': 'Lebanon', 'li': 'Liechtenstein', 'lk': 'Sri Lanka', 'lt': 'Lithuania', 'lu': 'Luxembourg', 'lv': 'Latvia', 'ma': 'Morocco', 'mc': 'Monaco', 'md': 'Moldova', 'me': 'Montenegro', 'mk': 'North Macedonia', 'mm': 'Myanmar', 'mn': 'Mongolia', 'mo': 'Macao', 'mt': 'Malta', 'mx': 'Mexico', 'my': 'Malaysia', 'ng': 'Nigeria', 'nl': 'Netherlands', 'no': 'Norway', 'np': 'Nepal', 'nz': 'New Zealand', 'pa': 'Panama', 'pe': 'Peru', 'ph': 'Philippines', 'pk': 'Pakistan', 'pl': 'Poland', 'pr': 'Puerto Rico', 'pt': 'Portugal', 'py': 'Paraguay', 'qa': 'Qatar', 'ro': 'Romania', 'rs': 'Serbia', 'ru': 'Russia', 'sa': 'Saudi Arabia', 'se': 'Sweden', 'sg': 'Singapore', 'si': 'Slovenia', 'sk': 'Slovakia', 'th': 'Thailand', 'tn': 'Tunisia', 'tr': 'Turkey', 'tw': 'Taiwan', 'ua': 'Ukraine', 'us': 'United States', 'uy': 'Uruguay', 'uz': 'Uzbekistan', 've': 'Venezuela', 'vn': 'Vietnam', 'za': 'South Africa'}
ALIASES = {"uk": "gb", "usa": "us", "america": "us", "england": "gb", "britain": "gb", "holland": "nl",
           "korea": "kr", "czech republic": "cz", "uae": "ae", "russian federation": "ru"}
BY_NAME = {v.lower(): k for k, v in NAMES.items()}
BY_NAME.update({"united states of america": "us", "great britain": "gb", "viet nam": "vn",
                "republic of korea": "kr", "korea republic of": "kr"})


def name(cc):
    return NAMES.get((cc or "").lower(), (cc or "Unknown").upper() if cc and cc != "xx" else "Unknown")


def code_for_name(text):
    t = (text or "").strip().lower()
    return BY_NAME.get(t) or ALIASES.get(t)
