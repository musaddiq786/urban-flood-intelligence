"""Human-readable explanation of a RiskResult in English and Marathi."""
from app.translations.catalog import CATEGORY_NAMES, FACTOR_NAMES, MESSAGES


def _names(lang: str, factors: list[str]) -> str:
    return ", ".join(FACTOR_NAMES[lang][f] for f in factors)


def build_explanation(result, no_live_cap: float) -> dict[str, str]:
    """`result` is a RiskResult (not imported here, to avoid a circular import)."""
    out = {}
    missing = [r["factor"] for r in result.factors if r["status"] == "MISSING"]
    stale = [r["factor"] for r in result.factors if r["status"] == "STALE"]
    top = sorted((r for r in result.factors if r["contribution"] > 0),
                 key=lambda r: r["contribution"], reverse=True)[:3]
    for lang in ("en", "mr"):
        m = MESSAGES[lang]
        parts = []
        if result.score is None:
            parts.append(m["no_data"])
        else:
            parts.append(m["summary"].format(
                score=result.score, category=CATEGORY_NAMES[lang][result.category],
                confidence=round(result.confidence)))
            if top:
                items = ", ".join(f"{FACTOR_NAMES[lang][r['factor']]} ({r['contribution']:.1f})"
                                  for r in top)
                parts.append(m["top"].format(items=items))
        if missing and result.score is not None:
            parts.append(m["missing"].format(items=_names(lang, missing)))
        if stale:
            parts.append(m["stale"].format(items=_names(lang, stale)))
        if "NO_LIVE_DATA" in result.flags:
            parts.append(m["no_live"].format(cap=round(no_live_cap)))
        if "INSUFFICIENT_FACTORS" in result.flags:
            used = sum(1 for r in result.factors if r["weight_effective"] > 0)
            parts.append(m["few_factors"].format(n=used, cap=round(no_live_cap)))
        if result.low_confidence:
            parts.append(m["low_conf"])
        if "LIVE_CORROBORATED" in result.flags:
            parts.append(m["corroborated"])
        parts.append(m["disclaimer"])
        out[lang] = " ".join(parts)
    return out
