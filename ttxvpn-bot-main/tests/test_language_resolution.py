from middlewares import i18n


class _User:
    def __init__(self, uid: int, language_code: str | None):
        self.id = uid
        self.language_code = language_code


def test_detect_language_maps_russian_clients_and_defaults_to_english():
    assert i18n.detect_language("ru") == "ru"
    assert i18n.detect_language("ru-RU") == "ru"
    assert i18n.detect_language("en-US") == "en"
    assert i18n.detect_language(None) == "en"


def test_translations_for_uses_client_language_for_unknown_user():
    t = i18n.translations_for(_User(999_001, "en-US"))
    assert t is i18n.get_translations("en")


def test_translations_for_prefers_stored_language():
    i18n.remember_language(999_002, "ru")
    t = i18n.translations_for(_User(999_002, "en-US"))
    assert t is i18n.get_translations("ru")


def test_translations_for_defaults_without_a_user():
    assert i18n.translations_for(None) is i18n.get_translations("ru")


def test_remember_language_falls_back_for_unsupported_code():
    i18n.remember_language(999_003, "de")
    assert i18n.translations_for(_User(999_003, "de")) is i18n.get_translations("ru")
