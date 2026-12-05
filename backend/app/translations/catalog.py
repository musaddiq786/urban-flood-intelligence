"""Backend message catalog (English / Marathi) for risk explanations and alert text."""

CATEGORY_NAMES = {
    "en": {"LOW": "Low", "MODERATE": "Moderate", "HIGH": "High", "CRITICAL": "Critical",
           "NO_DATA": "No data"},
    "mr": {"LOW": "कमी", "MODERATE": "मध्यम", "HIGH": "उच्च", "CRITICAL": "अतिगंभीर",
           "NO_DATA": "डेटा उपलब्ध नाही"},
}

FACTOR_NAMES = {
    "en": {"rainfall": "rainfall", "water_level": "water level", "elevation": "ground elevation",
           "drainage": "drainage", "historical": "past floods", "complaints": "citizen complaints"},
    "mr": {"rainfall": "पाऊस", "water_level": "पाण्याची पातळी", "elevation": "जमिनीची उंची",
           "drainage": "निचरा व्यवस्था", "historical": "पूर्वीचे पूर",
           "complaints": "नागरिक तक्रारी"},
}

MESSAGES = {
    "en": {
        "summary": "Risk score {score} ({category}), confidence {confidence}%.",
        "no_data": "No usable data for this area, so no risk score can be given.",
        "top": "Main contributors: {items}.",
        "missing": "Missing data (excluded, not counted as zero): {items}.",
        "stale": "Old data (lowers confidence): {items}.",
        "no_live": "No current rainfall or water-level reading, so the score is capped at {cap}.",
        "few_factors": "Only {n} data type(s) available, so the score is capped at {cap}. "
                       "More data is needed for a reliable assessment.",
        "low_conf": "LOW CONFIDENCE: treat as indicative only, not a reliable warning.",
        "corroborated": "An alert is still allowed: current rainfall and water level are both "
                        "recent and each reaches the alert level.",
        "disclaimer": "Decision-support estimate from a baseline formula. Not an official warning.",
    },
    "mr": {
        "summary": "जोखीम गुण {score} ({category}), विश्वासार्हता {confidence}%.",
        "no_data": "या भागासाठी वापरण्यायोग्य डेटा नाही, त्यामुळे जोखीम गुण देता येत नाही.",
        "top": "मुख्य घटक: {items}.",
        "missing": "अनुपलब्ध डेटा (वगळला, शून्य मानलेला नाही): {items}.",
        "stale": "जुना डेटा (विश्वासार्हता कमी करतो): {items}.",
        "no_live": "सध्याचे पाऊस किंवा पाणी पातळीचे मापन उपलब्ध नाही, म्हणून गुण {cap} पर्यंत मर्यादित आहे.",
        "few_factors": "फक्त {n} प्रकारचा डेटा उपलब्ध आहे, म्हणून गुण {cap} पर्यंत मर्यादित आहे. "
                       "खात्रीशीर मूल्यमापनासाठी अधिक डेटा आवश्यक आहे.",
        "low_conf": "कमी विश्वासार्हता: हे केवळ सूचक समजा, खात्रीशीर इशारा नव्हे.",
        "corroborated": "तरीही इशारा दिला जाऊ शकतो: सध्याचा पाऊस आणि पाण्याची पातळी दोन्ही "
                        "ताजे असून प्रत्येक इशारा पातळीला पोहोचते.",
        "disclaimer": "मूलभूत सूत्रावर आधारित निर्णय-सहाय्य अंदाज. अधिकृत इशारा नाही.",
    },
}

ALERT_REASONS = {
    "en": {
        "threshold": "Risk reached {category} (score {score}).",
        "rise": "Risk rose by {delta} points to {score} ({category}).",
    },
    "mr": {
        "threshold": "जोखीम {category} पातळीवर पोहोचली (गुण {score}).",
        "rise": "जोखीम {delta} गुणांनी वाढून {score} ({category}) झाली.",
    },
}
