"""openFDA client: label lookup, symptom matching and caching (offline)."""

from app.services.openfda import OpenFDAClient, symptom_terms


def test_symptom_synonyms_map_lay_terms():
    assert "dizziness" in symptom_terms("dizzy")
    assert "nausea" in symptom_terms("I have an upset stomach")


def test_known_side_effect_is_matched(fda):
    result = fda.check_adverse_reaction("lisinopril", "dizzy")
    assert result["label_found"] and result["matched"]
    assert any("dizziness" in m["excerpt"].lower() for m in result["matches"])
    assert result["set_id"] == "test-set-id-lisinopril-0001"
    assert "api.fda.gov" in result["source"]


def test_brand_name_lookup_falls_back(fda, fetcher):
    result = fda.check_adverse_reaction("Zestril", "cough")
    assert result["matched"]
    assert any("generic_name" in u for u in fetcher.urls)


def test_unlisted_symptom_returns_no_match(fda):
    result = fda.check_adverse_reaction("lisinopril", "hair loss")
    assert result["label_found"] and not result["matched"]
    assert "does not rule it out" in result["disclaimer"]


def test_unknown_drug(fda):
    result = fda.check_adverse_reaction("notarealdrugxyz", "headache")
    assert result["label_found"] is False


def test_results_are_cached(store, fetcher):
    client = OpenFDAClient(store=store, fetcher=fetcher)
    client.check_adverse_reaction("lisinopril", "cough")
    calls = len(fetcher.urls)
    client.check_adverse_reaction("lisinopril", "headache")
    assert len(fetcher.urls) == calls


def test_network_error_is_reported_not_raised(store):
    def boom(url, timeout):
        raise TimeoutError("timed out")

    result = OpenFDAClient(store=store, fetcher=boom).check_adverse_reaction("lisinopril", "cough")
    assert result["label_found"] is False and "unavailable" in result["error"]


def test_query_is_sanitised(fetcher):
    client = OpenFDAClient(fetcher=fetcher)
    client.fetch_label('lisinopril" OR 1:1')
    assert all("%22lisinopril+or+11%22" in u for u in fetcher.urls)
