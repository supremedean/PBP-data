"""Plain downloads and the constants everything shares. Uses only the standard library, so planning a run needs no installs."""
import time
import urllib.error
import urllib.request

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; PBP-Sim/1.0)"}
CURRENT = 2027  # seasons are named by the year they end in
NBA_TEAMS = range(1, 31)  # ESPN ids; anything else is an all-star or exhibition side


def get(url, tries=4, timeout=90):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as err:
            if err.code == 404 or i == tries - 1:
                raise
        except OSError:
            if i == tries - 1:
                raise
        time.sleep(2 ** i)
