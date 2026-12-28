"""Which of a business's offers an ad is about, from the ad's own words. The words to look for are configuration."""
import re


def _named(text: str, keywords: dict) -> list:
    spans = {key: [m.span() for w in words for m in re.finditer(rf"(?<!\w){re.escape(w)}(?!\w)", text, re.I)]
             for key, words in keywords.items()}
    found = [s for hits in spans.values() for s in hits]
    # Words inside a longer match do not count: "Master's" within "Master's in Italy" names only the latter.
    return [key for key, hits in spans.items()
            if any(not any(a <= s and e <= b and b - a > e - s for a, b in found) for s, e in hits)]


def match(ad_text: str, keywords: dict) -> str | None:
    """The one offer named. The headline (first line) counts first, since body text often mentions other things.
    None when the ad names no offer, or several."""
    found = _named(ad_text.split("\n", 1)[0], keywords) or _named(ad_text, keywords)
    return found[0] if len(found) == 1 else None
