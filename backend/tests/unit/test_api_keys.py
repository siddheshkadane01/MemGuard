"""Tests for API-key digest behavior."""

from memguard.core.api_keys import generate_api_key, hash_api_key


def test_generated_keys_are_high_entropy_and_pepper_bound() -> None:
    first_key = generate_api_key()
    second_key = generate_api_key()

    assert first_key.startswith("mg_live_")
    assert first_key != second_key
    assert hash_api_key(first_key, "pepper-a") == hash_api_key(first_key, "pepper-a")
    assert hash_api_key(first_key, "pepper-a") != hash_api_key(first_key, "pepper-b")
    assert first_key not in hash_api_key(first_key, "pepper-a")
