"""Windscribe (Build-a-Plan). No third-party API: the user downloads WireGuard .conf files from
WINDSCRIBE_CONFIG_URL and imports them; imported.py routes Windscribe confs through here so they get
provider "windscribe" and a country/city from the filename or endpoint host.

Filenames look like 'Windscribe-Toronto-Comfort Zone.conf' (city-nickname) or 'wg_CA-Toronto.conf';
endpoint hosts like 'ca-021.whiskergalaxy.com' / 'us-central-005.windscribe.com' start with the country code.
"""
import os, re

from . import countries

WINDSCRIBE_CONFIG_URL = "https://windscribe.com/getconfig/wireguard"
_HOST_RE = re.compile(r"(^|\.)(windscribe\.com|whiskergalaxy\.com|totallyacdn\.com|windscribe\.net)$", re.I)

# Windscribe location city -> country code (cities that appear in their config names)
CITY_CC = {
    "toronto": "ca", "montreal": "ca", "vancouver": "ca",
    "new york": "us", "boston": "us", "chicago": "us", "dallas": "us", "denver": "us", "atlanta": "us",
    "miami": "us", "seattle": "us", "los angeles": "us", "san francisco": "us", "silicon valley": "us",
    "las vegas": "us", "phoenix": "us", "salt lake city": "us", "houston": "us", "philadelphia": "us",
    "washington dc": "us", "charlotte": "us", "kansas city": "us", "portland": "us", "san jose": "us",
    "london": "gb", "manchester": "gb", "edinburgh": "gb", "amsterdam": "nl", "frankfurt": "de",
    "berlin": "de", "paris": "fr", "marseille": "fr", "zurich": "ch", "vienna": "at", "brussels": "be",
    "stockholm": "se", "oslo": "no", "copenhagen": "dk", "helsinki": "fi", "dublin": "ie", "madrid": "es",
    "barcelona": "es", "milan": "it", "rome": "it", "lisbon": "pt", "warsaw": "pl", "prague": "cz",
    "bucharest": "ro", "budapest": "hu", "sofia": "bg", "athens": "gr", "istanbul": "tr", "kyiv": "ua",
    "riga": "lv", "vilnius": "lt", "tallinn": "ee", "reykjavik": "is", "belgrade": "rs", "zagreb": "hr",
    "tokyo": "jp", "osaka": "jp", "seoul": "kr", "hong kong": "hk", "singapore": "sg", "sydney": "au",
    "melbourne": "au", "perth": "au", "brisbane": "au", "auckland": "nz", "mumbai": "in", "tel aviv": "il",
    "dubai": "ae", "johannesburg": "za", "sao paulo": "br", "mexico city": "mx", "buenos aires": "ar",
    "santiago": "cl", "bogota": "co", "lima": "pe", "jakarta": "id", "kuala lumpur": "my", "bangkok": "th",
    "hanoi": "vn", "manila": "ph", "taipei": "tw", "chisinau": "md", "tbilisi": "ge", "nicosia": "cy",
}


def is_windscribe(filename, endpoint_host=""):
    base = os.path.basename(filename or "").lower()
    return bool(_HOST_RE.search(endpoint_host or "")) or base.startswith("windscribe") or base.startswith("wg_")


def location(filename, endpoint_host=""):
    """(country_code, city) from filename, then from endpoint host prefix; ('xx', '') if unknown."""
    base = os.path.splitext(os.path.basename(filename or ""))[0]
    stem = re.sub(r"^(windscribe|wg)[\s_\-]*", "", base, flags=re.I)
    parts = [p.strip() for p in re.split(r"[-_]", stem) if p.strip()]
    cc, city = "", ""
    for p in parts:
        low = p.lower()
        if not cc and len(low) == 2 and low in countries.NAMES:
            cc = low; continue
        if not city and low in CITY_CC:
            city = p.title() if p.islower() else p
            cc = cc or CITY_CC[low]
        elif not cc and countries.code_for_name(low):
            cc = countries.code_for_name(low)
    if not cc and endpoint_host:
        m = re.match(r"^([a-z]{2})[-.\d]", endpoint_host.lower())
        if m and m.group(1) in countries.NAMES:
            cc = m.group(1)
    return cc or "xx", city
