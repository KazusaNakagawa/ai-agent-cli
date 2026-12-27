// Server Components only: next/headers fails loudly if a client imports it.
import { cookies, headers } from "next/headers"

import { LOCALE_COOKIE, type Locale, resolveLocale } from "./locale"
import { createTranslator, type Translate } from "./translate"

// The locale of the current request: the saved cookie, else Accept-Language.
export async function getServerLocale(): Promise<Locale> {
  return resolveLocale(
    (await cookies()).get(LOCALE_COOKIE)?.value,
    (await headers()).get("accept-language"),
  )
}

// Translator for Server Components (page headers and the like).
export async function getServerT(): Promise<Translate> {
  return createTranslator(await getServerLocale())
}
