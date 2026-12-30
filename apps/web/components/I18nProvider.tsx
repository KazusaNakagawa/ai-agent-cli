"use client"
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react"

import { DEFAULT_LOCALE, type Locale, localeCookie } from "@/lib/i18n/locale"
import { createTranslator, type Translate } from "@/lib/i18n/translate"

type Ctx = {
  locale: Locale
  setLocale: (l: Locale) => void
  t: Translate
}

// Outside a provider (unit tests that render one component) everything reads
// English, so components never need a provider just to render.
const fallback: Ctx = {
  locale: DEFAULT_LOCALE,
  setLocale: () => {},
  t: createTranslator(DEFAULT_LOCALE),
}

const I18nContext = createContext<Ctx>(fallback)

export function I18nProvider({
  initialLocale,
  children,
}: {
  // Resolved on the server from the cookie / Accept-Language, so the first
  // client render matches the server markup.
  initialLocale: Locale
  children: React.ReactNode
}) {
  const [locale, setLocaleState] = useState<Locale>(initialLocale)

  useEffect(() => {
    document.documentElement.lang = locale
  }, [locale])

  const setLocale = useCallback((l: Locale) => {
    setLocaleState(l)
    // Read by the root layout on the next request.
    document.cookie = localeCookie(l)
  }, [])

  const value = useMemo<Ctx>(
    () => ({ locale, setLocale, t: createTranslator(locale) }),
    [locale, setLocale],
  )
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>
}

export function useLocale(): Pick<Ctx, "locale" | "setLocale"> {
  const { locale, setLocale } = useContext(I18nContext)
  return { locale, setLocale }
}

export function useT(): Translate {
  return useContext(I18nContext).t
}

// A translator whose identity never changes, for stores and callbacks: listing
// it as a dependency must not re-run effects (refetches, job resumes) when the
// language is switched. Messages use the language current when they are built.
export function useStableT(): Translate {
  const t = useT()
  const ref = useRef(t)
  ref.current = t
  return useCallback<Translate>((key, params) => ref.current(key, params), [])
}
