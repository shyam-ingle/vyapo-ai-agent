"""Which of a business's offers an ad is about, from the ad's own words. The words to look for are configuration."""
import re


def _named(text: str, keywords: dict) -> list:
    return [key for key, words in keywords.items()
            if any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text, re.I) for w in words)]


def match(ad_text: str, keywords: dict) -> str | None:
    """The one offer named. The headline (first line) counts first, since body text often mentions other things.
    None when the ad names no offer, or several."""
    found = _named(ad_text.split("\n", 1)[0], keywords) or _named(ad_text, keywords)
    return found[0] if len(found) == 1 else None
