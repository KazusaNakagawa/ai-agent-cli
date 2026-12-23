import { DEFAULT_LOCALE, isLocale } from "./locale"
import { createTranslator, type Translate } from "./translate"

// Translator for client code outside React (job definitions, upload helpers).
// I18nProvider keeps <html lang> on the active locale, so it is read per call.
export const liveT: Translate = (key, params) => {
  const lang = typeof document === "undefined" ? "" : document.documentElement.lang
  return createTranslator(isLocale(lang) ? lang : DEFAULT_LOCALE)(key, params)
}
