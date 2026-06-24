"""
i18n.py - نظام تعدد اللغات (Internationalization)
=================================================
يوفّر مدير لغة مركزي (LanguageManager) يقرأ قواميس JSON من مجلد `locales/`
ويتيح تبديل اللغة لحظياً عبر دالة الترجمة t(key, **kwargs).

الاستخدام:
    from i18n import t, LANG
    label_text = t("dashboard.served")
    msg = t("toast.car_queued", name="Tesla")
    LANG.set_language("en")          # يبدّل اللغة ويُشعِر كل المشتركين
    LANG.subscribe(self._refresh_language)
"""

import os
import json

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_LOCALES_DIR = os.path.join(_BASE_DIR, "locales")
_SETTINGS_FILE = os.path.join(_BASE_DIR, "settings.json")

DEFAULT_LANGUAGE = "ar"
FALLBACK_LANGUAGE = "en"


class LanguageManager:
    """مدير لغة مفرد (Singleton-style) يُحمَّل مرة واحدة عند الاستيراد."""

    def __init__(self):
        self.available = ["ar", "en"]
        self._translations = {}          # {"ar": {...}, "en": {...}}
        self._subscribers = []           # دوال تُستدعى عند تغيير اللغة
        self.current_language = self._load_saved_language()
        self.load()

    # ----------------------------------------------------------------- تحميل
    def load(self):
        """يقرأ كل ملفات JSON المتاحة من مجلد locales/."""
        self._translations = {}
        for lang in self.available:
            path = os.path.join(_LOCALES_DIR, f"{lang}.json")
            try:
                with open(path, "r", encoding="utf-8") as f:
                    self._translations[lang] = json.load(f)
            except (OSError, json.JSONDecodeError):
                self._translations[lang] = {}

    def _load_saved_language(self):
        try:
            with open(_SETTINGS_FILE, "r", encoding="utf-8") as f:
                lang = json.load(f).get("language", DEFAULT_LANGUAGE)
                return lang if lang in ("ar", "en") else DEFAULT_LANGUAGE
        except (OSError, json.JSONDecodeError):
            return DEFAULT_LANGUAGE

    def _save_language(self):
        try:
            with open(_SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump({"language": self.current_language}, f, ensure_ascii=False, indent=2)
        except OSError:
            pass

    # --------------------------------------------------------------- الترجمة
    def _lookup(self, lang, key):
        """يبحث عن مفتاح منقّط (مثل dashboard.served) داخل قاموس لغة محدّدة."""
        node = self._translations.get(lang, {})
        for part in key.split("."):
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                return None
        return node if isinstance(node, str) else None

    def t(self, key, **kwargs):
        """
        يُرجع القيمة المترجمة للمفتاح في اللغة الحالية.
        - يطبّق str.format(**kwargs) للقوالب التي تحوي {placeholders}.
        - عند غياب المفتاح: يرجع للإنجليزية، ثم للمفتاح الخام (دون انهيار).
        """
        value = self._lookup(self.current_language, key)
        if value is None:
            value = self._lookup(FALLBACK_LANGUAGE, key)
        if value is None:
            return key  # المفتاح الخام يجعل الفجوات مرئية بدل الانهيار
        if kwargs:
            try:
                return value.format(**kwargs)
            except (KeyError, IndexError, ValueError):
                return value
        return value

    def values_for(self, *keys):
        """يُرجع قائمة بالقيم المترجمة (مفيدة لقوائم مثل CTkComboBox)."""
        return [self.t(k) for k in keys]

    # ----------------------------------------------------------- تبديل اللغة
    def set_language(self, lang):
        if lang not in self.available or lang == self.current_language:
            if lang not in self.available:
                return
        self.current_language = lang
        self._save_language()
        self._notify()

    def subscribe(self, callback):
        """يسجّل دالة تحديث تُستدعى بعد كل تغيير لغة (مثل _refresh_language)."""
        if callback not in self._subscribers:
            self._subscribers.append(callback)

    def unsubscribe(self, callback):
        if callback in self._subscribers:
            self._subscribers.remove(callback)

    def _notify(self):
        for cb in list(self._subscribers):
            try:
                cb()
            except Exception:
                # لا نسمح لخطأ في مكوّن واحد بإيقاف تحديث بقية المكوّنات
                pass


# المثيل المفرد المشترك + اختصار دالة الترجمة لكل الوحدات
LANG = LanguageManager()
t = LANG.t
